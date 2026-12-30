"""第 2 阶段：ANDI/AIA NetCDF (.cdf) 格式读取器。

AIA (Analytical Instrument Association) / ANDI-MS 是 GC-MS、LC-MS 常用的开放格式，
本质是 NetCDF classic（文件头魔数 b"CDF\\x01" 或 b"CDF\\x02"，即 32 位/64 位偏移版本）。

本读取器把一个 .cdf 文件解析为统一中间模型 ParsedSample：
    全局属性 + instrument_* 变量              -> RunMetadata（含 raw_attributes 无损保留）
    scan_acquisition_time / total_intensity /
    actual_scan_number / scan_index / point_count -> ScanTable（每次扫描的摘要）
    mass_values / intensity_values            -> SignalTable（点级 m/z 与强度）
    TIC 色谱图                                -> Chromatogram(kind=TIC)

处理要点（以 MTBLS866 的 20150914-SN*.CDF 实测为准）：
    - mass_values / time_values / intensity_values 是 NetCDF 记录变量（record variable），
      在文件中按点交错存放；scipy.io.netcdf_file 会自动解交错，按普通一维数组读取即可；
    - time_values 对 GC-MS 全为填充值（NC_FILL_FLOAT ≈ 9.97e36），无意义，不进入中间模型；
    - resolution / scan_duration / inter_scan_time / a_d_sampling_rate / time_range_* 恒为 -9999，
      mass_range_min 恒为 0，均不进入中间模型；
    - AIA 的 instrument_mfr / instrument_model 等常为空白字符串，统一归一化为 None；
    - 所有数值数组统一转为本机字节序：float -> float64，int -> int64。
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import ValidationError
from scipy.io import netcdf_file

from detect_api.core.exceptions import CorruptedFileError
from detect_api.models import (
    AcquisitionInfo,
    Chromatogram,
    ChromatogramKind,
    DataFormat,
    InstrumentInfo,
    ParsedSample,
    Polarity,
    RunMetadata,
    ScanTable,
    SignalTable,
)
from detect_api.readers.base import RawDataReader
from detect_api.readers.registry import register_reader

PARSER_NAME = "cdf_aia"
PARSER_VERSION = "1.0.0"

# NetCDF classic 魔数：'CDF' + 版本字节（1=classic, 2=64-bit offset）
_CDF_PREFIX = b"CDF"
_CDF_VERSIONS = (b"\x01", b"\x02")

# AIA 的 instrument_* 字符变量 -> InstrumentInfo 字段
_INSTRUMENT_VARS = {
    "instrument_name": "name",
    "instrument_mfr": "manufacturer",
    "instrument_model": "model",
    "instrument_serial_no": "serial_number",
    "instrument_sw_version": "software_version",
    "instrument_fw_version": "firmware_version",
    "instrument_comments": "comments",
}


# ---------------------------------------------------------------------------
# 模块级工具函数
# ---------------------------------------------------------------------------

def _sha256_of_file(path: Path, chunk_size: int = 1 << 20) -> str:
    """分块计算文件 SHA-256（1 MiB/块），不把大文件整体读入内存。"""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decode_text(value: Any) -> str | None:
    """把 NetCDF 字符属性 / 字符变量解码为 str。

    支持 bytes、str、字符数组（|S1 ndarray，行优先拼成字符串）；
    去掉 \\x00 与首尾空白；结果为空串时返回 None（AIA 用空格填充表示“未设置”）。
    """
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, np.bytes_)):
        text = bytes(value).decode("latin-1")
    elif isinstance(value, str):
        text = value
    elif isinstance(value, np.ndarray):
        flat = value.ravel()
        if flat.dtype.kind == "S":
            # 字符数组中每个元素可能是 1 字节 |S1，也可能是定长 |S32
            text = b"".join(bytes(x) for x in flat).decode("latin-1")
        else:
            text = "".join(str(x) for x in flat.tolist())
    else:
        text = str(value)
    text = text.replace("\x00", "").strip()
    return text or None


def _to_plain_value(value: Any) -> str | int | float:
    """把 NetCDF 全局属性值转成 JSON 友好的 Python 标量（str | int | float）。

    RunMetadata.raw_attributes 只接受这三种类型：
    - bytes -> 解码字符串；
    - numpy 标量 -> Python int / float；
    - 数组属性：单元素取标量，多元素转成字符串保存（无损保留原值）。
    """
    if isinstance(value, (bytes, bytearray, np.bytes_)):
        return bytes(value).decode("latin-1").replace("\x00", "").strip()
    if isinstance(value, str):
        return value
    if isinstance(value, np.ndarray):
        if value.size == 1:
            return _to_plain_value(value.ravel()[0])
        return str(value.tolist())
    if isinstance(value, (np.bool_, bool)):
        return int(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, (int, float)):
        return value
    return str(value)


def _parse_aia_timestamp(value: str | None) -> datetime | None:
    """解析 AIA 时间戳（如 '20150915025900+0200'）为带时区 datetime；格式不符返回 None。"""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y%m%d%H%M%S%z")
    except ValueError:
        return None


def _parse_polarity(text: str | None) -> Polarity:
    """把 AIA 的 test_ionization_polarity 文本（'Positive Polarity' 等）映射为 Polarity。"""
    if not text:
        return Polarity.UNKNOWN
    lowered = text.strip().lower()
    if lowered.startswith("neg") or lowered == "-":
        return Polarity.NEGATIVE
    if lowered.startswith("pos") or lowered == "+":
        return Polarity.POSITIVE
    return Polarity.UNKNOWN


# ---------------------------------------------------------------------------
# 读取器
# ---------------------------------------------------------------------------

@register_reader
class CdfAiaReader(RawDataReader):
    """ANDI/AIA NetCDF (.cdf) 原始数据读取器。"""

    format = DataFormat.CDF_AIA
    extensions = (".cdf",)

    # ------------------------------ 接口：识别 ------------------------------

    @classmethod
    def can_read(cls, path: Path) -> bool:
        """文件头前 4 字节为 'CDF' + 版本字节 1/2 即判定为 NetCDF classic（AIA）。

        只认魔数不认后缀；文件不存在/不可读时返回 False，不抛异常。
        """
        try:
            with open(path, "rb") as fh:
                head = fh.read(4)
        except OSError:
            return False
        return len(head) == 4 and head[:3] == _CDF_PREFIX and head[3:4] in _CDF_VERSIONS

    # ------------------------------ 接口：元数据 ------------------------------

    def read_metadata(self, path: Path) -> RunMetadata:
        """只解析文件头（全局属性、instrument_* 变量、扫描/点数量与范围），返回 RunMetadata。"""
        p = self._require_file(path)
        with self._open(p) as f:
            return self._parse_metadata(f, p)

    # ------------------------------ 接口：完整解析 ------------------------------

    def read(self, path: Path) -> ParsedSample:
        """完整解析 .cdf 文件为统一中间模型 ParsedSample（peaks 为 None，chromatograms 含 TIC）。"""
        p = self._require_file(path)
        with self._open(p) as f:
            meta = self._parse_metadata(f, p)
            scans = self._parse_scans(f, meta)
            signals = self._parse_signals(f)
            # 数据完整性检查（非致命）：存储的 total_intensity 是否等于各扫描强度之和
            warnings = self._check_tic_consistency(scans, signals)
            tic = Chromatogram(
                name="TIC",
                kind=ChromatogramKind.TIC,
                retention_time_s=scans.retention_time_s,
                intensity=scans.total_intensity,
            )
            return ParsedSample(
                metadata=meta,
                scans=scans,
                signals=signals,
                chromatograms=[tic],
                warnings=warnings,
            )

    # ------------------------------ 内部：打开与取变量 ------------------------------

    @staticmethod
    @contextmanager
    def _open(path: Path) -> Iterator[Any]:
        """打开 NetCDF classic 文件；任何解析/校验异常统一包装为 CorruptedFileError。"""
        try:
            f = netcdf_file(str(path), mode="r", mmap=False)
        except Exception as exc:  # 文件头损坏、不是合法 NetCDF 等
            raise CorruptedFileError(f"{path.name}: 无法作为 NetCDF classic 打开: {exc}") from exc
        try:
            yield f
        except CorruptedFileError:
            raise
        except ValidationError as exc:
            raise CorruptedFileError(f"{path.name}: 数据不符合统一中间模型约束: {exc}") from exc
        except Exception as exc:  # 缺变量、数据类型异常等
            raise CorruptedFileError(f"{path.name}: 读取失败: {type(exc).__name__}: {exc}") from exc
        finally:
            f.close()

    @staticmethod
    def _var_array(f: Any, name: str) -> np.ndarray:
        """读取一维数值变量，并转为本机字节序的 float64（scipy 读出的可能是大端 >f4/>f8）。"""
        if name not in f.variables:
            raise CorruptedFileError(f"缺少必需变量: {name}")
        arr = np.asarray(f.variables[name].data, dtype=np.float64)
        return np.array(arr.ravel(), dtype=np.float64, copy=True)

    @classmethod
    def _var_int_array(cls, f: Any, name: str) -> np.ndarray:
        """读取一维整数变量并转为 int64。"""
        return cls._var_array(f, name).astype(np.int64)

    # ------------------------------ 内部：元数据解析 ------------------------------

    def _parse_metadata(self, f: Any, path: Path) -> RunMetadata:
        # 全局属性：全部无损转入 raw_attributes（键名保持文件原样）
        raw_attrs = {str(k): _to_plain_value(v) for k, v in dict(getattr(f, "_attributes", {})).items()}

        def attr_text(key: str) -> str | None:
            value = raw_attrs.get(key)
            if isinstance(value, str):
                return value or None
            return None if value is None else str(value)

        # 用扫描时间与 m/z 数组确定数据规模与范围
        rt = self._var_array(f, "scan_acquisition_time")
        mass = self._var_array(f, "mass_values")
        if rt.size == 0:
            raise CorruptedFileError(f"{path.name}: 文件中没有任何扫描")
        if mass.size == 0:
            raise CorruptedFileError(f"{path.name}: mass_values 为空")

        # 仪器信息：instrument_* 字符变量（空白字符串 -> None）
        instrument_fields: dict[str, str | None] = {}
        for var_name, field_name in _INSTRUMENT_VARS.items():
            if var_name in f.variables:
                instrument_fields[field_name] = _decode_text(f.variables[var_name].data)
        instrument = InstrumentInfo(**instrument_fields)

        # 采集条件：来自 AIA 全局属性
        acquisition = AcquisitionInfo(
            experiment_type=attr_text("experiment_type"),
            method_name=attr_text("external_file_ref_0"),
            ionization_mode=attr_text("test_ionization_mode"),
            ionization_polarity=_parse_polarity(attr_text("test_ionization_polarity")),
            scan_function=attr_text("test_scan_function"),
            detector_type=attr_text("test_detector_type"),
        )

        return RunMetadata(
            source_file=path.name,
            source_format=DataFormat.CDF_AIA,
            file_size_bytes=path.stat().st_size,
            file_sha256=_sha256_of_file(path),
            parsed_at=datetime.now(timezone.utc),
            parser_name=PARSER_NAME,
            parser_version=PARSER_VERSION,
            sample_name=attr_text("sample_name"),  # AIA 可选属性，MTBLS866 文件中没有
            acquired_at=_parse_aia_timestamp(attr_text("experiment_date_time_stamp")),
            acquisition=acquisition,
            instrument=instrument,
            scan_count=int(rt.size),
            point_count=int(mass.size),
            retention_time_start_s=float(rt[0]),
            retention_time_end_s=float(rt[-1]),
            mz_min=float(mass.min()),
            mz_max=float(mass.max()),
            raw_attributes=raw_attrs,
        )

    # ------------------------------ 内部：扫描表 / 点级数据 ------------------------------

    def _parse_scans(self, f: Any, meta: RunMetadata) -> ScanTable:
        """读取每次扫描的摘要列，构造 ScanTable。"""
        rt = self._var_array(f, "scan_acquisition_time")
        total_intensity = self._var_array(f, "total_intensity")
        point_start = self._var_int_array(f, "scan_index")
        point_count = self._var_int_array(f, "point_count")
        if "actual_scan_number" in f.variables:
            scan_number = self._var_int_array(f, "actual_scan_number")
        else:
            # 个别文件可能没有扫序号变量，用 0..n-1 兜底
            scan_number = np.arange(rt.size, dtype=np.int64)
        return ScanTable(
            scan_number=scan_number,
            retention_time_s=rt,
            total_intensity=total_intensity,
            point_start=point_start,
            point_count=point_count,
            ms_level=1,  # AIA 全扫描 GC-MS 均为一级质谱
            polarity=meta.acquisition.ionization_polarity,
        )

    def _parse_signals(self, f: Any) -> SignalTable:
        """读取点级 m/z 与强度数组（mass_values / intensity_values 已由 scipy 解交错）。"""
        mass = self._var_array(f, "mass_values")
        intensity = self._var_array(f, "intensity_values")
        return SignalTable(mass_values=mass, intensity_values=intensity)

    @staticmethod
    def _check_tic_consistency(scans: ScanTable, signals: SignalTable) -> list[str]:
        """检查存储的 total_intensity 是否等于各扫描强度之和。

        不一致只产生 warning（写入 ParsedSample.warnings），不判为损坏：
        MTBLS866 的 SN02/06/08/11 实测严格相等，但个别厂商导出的文件可能不同。
        """
        if scans.scan_count == 0:
            return []
        stored = scans.total_intensity
        if int((scans.point_start + scans.point_count).max()) > len(signals):
            # 区间越界由 ParsedSample 校验统一报错，这里不重复处理
            return []
        sums = np.add.reduceat(signals.intensity_values, scans.point_start)
        rel = np.abs(sums - stored) / np.maximum(np.abs(stored), 1e-12)
        bad = np.flatnonzero(rel > 1e-3)
        if bad.size == 0:
            return []
        first = int(bad[0])
        return [
            f"total_intensity 与强度求和不一致：{bad.size}/{scans.scan_count} 个扫描相对偏差 > 0.1%"
            f"（如第 {first} 个扫描：存储值 {stored[first]:.6g}，强度之和 {sums[first]:.6g}）"
        ]
