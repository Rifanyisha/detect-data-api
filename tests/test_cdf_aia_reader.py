"""第 2 阶段：CdfAiaReader（ANDI/AIA NetCDF .cdf 读取器）测试。

Part 1：用 scipy.io.netcdf_file 写一个迷你 AIA 风格 NetCDF classic 文件，单元测试各分支；
Part 2：用真实数据 20150914-SN06 / SN08 / SN11.CDF 做集成测试（文件不存在时自动跳过）。
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from scipy.io import netcdf_file

from detect_api.core.exceptions import CorruptedFileError, SourceFileNotFoundError
from detect_api.models import ChromatogramKind, DataFormat, ParsedSample, Polarity, RunMetadata
from detect_api.readers import (
    read_sample,
    read_sample_metadata,
    registered_readers,
    resolve_reader,
)
from detect_api.readers.cdf_aia import PARSER_NAME, PARSER_VERSION, CdfAiaReader

# ---------------------------------------------------------------------------
# 迷你 AIA 夹具
# ---------------------------------------------------------------------------

DEFAULT_RT = [10.0, 10.5, 11.0]
# 三次扫描的点：scan0 = [50, 60]，scan1 = [50, 55, 70]，scan2 = [50, 60]
DEFAULT_MASS = [50.0, 60.0, 50.0, 55.0, 70.0, 50.0, 60.0]
DEFAULT_INTENSITY = [300.0, 400.0, 500.0, 300.0, 400.0, 400.0, 500.0]
DEFAULT_TIC = [700.0, 1200.0, 900.0]  # = 每次扫描强度之和


def _create_char_var(f, name: str, text: str, width: int = 32) -> None:
    """写一个 AIA 风格的定长字符变量（dims: instrument_number x _32_byte_string）。"""
    var = f.createVariable(name, "c", ("instrument_number", "_32_byte_string"))
    raw = text.encode("latin-1").ljust(width, b"\x00")
    var[:] = np.array([raw], dtype=f"S{width}").view("S1").reshape(1, width)


def write_aia_fixture(
    path: Path,
    *,
    tic: list[float] | None = None,
    polarity: str = "Positive Polarity",
    include_mass_values: bool = True,
) -> Path:
    """在 path 写出一个最小的 AIA/ANDI 风格 NetCDF classic 文件（CDF v1）。"""
    f = netcdf_file(str(path), "w", version=1)
    try:
        # ---- 全局属性 ----
        f.experiment_type = "Centroided Mass Spectrum"
        f.test_ionization_mode = "Electron Impact"
        f.test_ionization_polarity = polarity
        f.test_scan_function = "Mass Scan"
        f.test_detector_type = "Electron Multiplier"
        f.external_file_ref_0 = "TEST_METHOD_50_600"
        f.experiment_date_time_stamp = "20150915025900+0200"
        f.sample_state = "Other State"
        f.number_of_times_processed = np.int32(1)

        # ---- 维度：无限制维 point_number 必须先创建（scipy 写文件的限制）----
        f.createDimension("point_number", None)
        f.createDimension("scan_number", len(DEFAULT_RT))
        f.createDimension("_32_byte_string", 32)
        f.createDimension("instrument_number", 1)

        # ---- 扫描级变量 ----
        scan_vars = [
            ("scan_acquisition_time", "d", DEFAULT_RT),
            ("total_intensity", "d", DEFAULT_TIC if tic is None else tic),
            ("scan_index", "i", [0, 2, 5]),
            ("point_count", "i", [2, 3, 2]),
            ("actual_scan_number", "i", [0, 1, 2]),
        ]
        for name, typ, values in scan_vars:
            var = f.createVariable(name, typ, ("scan_number",))
            var[:] = np.array(values)

        # ---- 记录变量（点级，文件中交错存放）----
        if include_mass_values:
            var_mass = f.createVariable("mass_values", "f", ("point_number",))
        var_time = f.createVariable("time_values", "f", ("point_number",))
        var_inten = f.createVariable("intensity_values", "f", ("point_number",))
        if include_mass_values:
            var_mass[:] = np.array(DEFAULT_MASS, dtype=np.float32)
        var_time[:] = np.full(len(DEFAULT_MASS), 9.96921e36, dtype=np.float32)  # 填充值
        var_inten[:] = np.array(DEFAULT_INTENSITY, dtype=np.float32)

        # ---- 仪器字符变量 ----
        _create_char_var(f, "instrument_name", "Gas Chromatograph")
        _create_char_var(f, "instrument_mfr", " " * 32)  # 全空白 -> 应归一化为 None
        _create_char_var(f, "instrument_model", "GCMS-QP2020")
    finally:
        f.close()
    return path


# ---------------------------------------------------------------------------
# Part 1：单元测试
# ---------------------------------------------------------------------------

def test_reader_is_registered():
    assert registered_readers().get(DataFormat.CDF_AIA) is CdfAiaReader


def test_can_read_checks_cdf_magic(tmp_path):
    good = write_aia_fixture(tmp_path / "good.CDF")
    assert CdfAiaReader.can_read(good) is True

    fake = tmp_path / "fake.CDF"  # 后缀是 .cdf 但魔数不对
    fake.write_bytes(b"XXXX" + b"\x00" * 32)
    assert CdfAiaReader.can_read(fake) is False

    hdf5 = tmp_path / "hdf5.cdf"  # HDF5 魔数（NetCDF-4），scipy netcdf_file 不支持
    hdf5.write_bytes(b"\x89HDF\r\n\x1a\n" + b"\x00" * 16)
    assert CdfAiaReader.can_read(hdf5) is False

    assert CdfAiaReader.can_read(tmp_path / "missing.CDF") is False


def test_dispatcher_routes_cdf_to_cdf_reader(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    assert isinstance(resolve_reader(path), CdfAiaReader)
    assert isinstance(read_sample(path), ParsedSample)


def test_read_maps_all_fields(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    sample = CdfAiaReader().read(path)
    meta = sample.metadata

    # --- 溯源 ---
    assert meta.source_file == "mini.CDF"
    assert meta.source_format == DataFormat.CDF_AIA
    assert meta.file_size_bytes == path.stat().st_size
    assert meta.file_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert meta.parsed_at.tzinfo is not None
    assert meta.parser_name == PARSER_NAME == "cdf_aia"
    assert meta.parser_version == PARSER_VERSION == "1.0.0"

    # --- 实验信息 ---
    assert meta.sample_name is None
    assert meta.acquired_at == datetime(2015, 9, 15, 2, 59, 0, tzinfo=timezone(timedelta(hours=2)))
    assert meta.acquisition.experiment_type == "Centroided Mass Spectrum"
    assert meta.acquisition.method_name == "TEST_METHOD_50_600"
    assert meta.acquisition.ionization_mode == "Electron Impact"
    assert meta.acquisition.ionization_polarity == Polarity.POSITIVE
    assert meta.acquisition.scan_function == "Mass Scan"
    assert meta.acquisition.detector_type == "Electron Multiplier"
    assert meta.instrument.name == "Gas Chromatograph"
    assert meta.instrument.manufacturer is None  # 全空白字符串归一化为 None
    assert meta.instrument.model == "GCMS-QP2020"

    # --- 原始全局属性无损保留 ---
    assert meta.raw_attributes["experiment_type"] == "Centroided Mass Spectrum"
    assert meta.raw_attributes["experiment_date_time_stamp"] == "20150915025900+0200"
    assert meta.raw_attributes["number_of_times_processed"] == 1

    # --- 规模与范围 ---
    assert meta.scan_count == 3
    assert meta.point_count == 7
    assert meta.retention_time_start_s == 10.0
    assert meta.retention_time_end_s == 11.0
    assert meta.mz_min == 50.0
    assert meta.mz_max == 70.0

    # --- ScanTable ---
    scans = sample.scans
    assert scans.scan_count == 3
    assert scans.scan_number.tolist() == [0, 1, 2]
    assert scans.retention_time_s.tolist() == [10.0, 10.5, 11.0]
    assert scans.total_intensity.tolist() == [700.0, 1200.0, 900.0]
    assert scans.point_start.tolist() == [0, 2, 5]
    assert scans.point_count.tolist() == [2, 3, 2]
    assert scans.ms_level == 1
    assert scans.polarity == Polarity.POSITIVE

    # --- SignalTable（记录变量已正确解交错）---
    assert sample.signals.mass_values.dtype == np.float64
    assert sample.signals.mass_values.tolist() == DEFAULT_MASS
    assert sample.signals.intensity_values.tolist() == DEFAULT_INTENSITY

    # --- TIC 色谱图与按扫描切片 ---
    assert len(sample.chromatograms) == 1
    tic = sample.chromatograms[0]
    assert tic.name == "TIC" and tic.kind == ChromatogramKind.TIC
    assert tic.retention_time_s.tolist() == [10.0, 10.5, 11.0]
    assert tic.intensity.tolist() == [700.0, 1200.0, 900.0]
    mz, inten = sample.get_spectrum(1)
    assert mz.tolist() == [50.0, 55.0, 70.0]
    assert inten.tolist() == [500.0, 300.0, 400.0]

    # --- 第 2 阶段不产出峰；TIC 与强度和一致 -> 无 warning ---
    assert sample.peaks is None
    assert sample.warnings == []


def test_read_metadata_matches_full_read(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    meta = CdfAiaReader().read_metadata(path)
    assert isinstance(meta, RunMetadata)

    full = CdfAiaReader().read(path).metadata
    for field in (
        "source_file",
        "file_sha256",
        "acquisition",
        "instrument",
        "raw_attributes",
        "scan_count",
        "point_count",
        "retention_time_start_s",
        "retention_time_end_s",
        "mz_min",
        "mz_max",
        "acquired_at",
    ):
        assert getattr(meta, field) == getattr(full, field), field

    # 走路由入口
    via_dispatch = read_sample_metadata(path)
    assert via_dispatch.file_sha256 == meta.file_sha256


def test_tic_mismatch_only_produces_warning(tmp_path):
    path = write_aia_fixture(tmp_path / "bad_tic.CDF", tic=[700.0, 999.0, 900.0])
    sample = CdfAiaReader().read(path)
    assert len(sample.warnings) == 1
    assert "total_intensity" in sample.warnings[0]
    # 仍然保留文件里存储的值，不擅自改写
    assert sample.scans.total_intensity.tolist() == [700.0, 999.0, 900.0]


def test_negative_polarity_is_mapped(tmp_path):
    path = write_aia_fixture(tmp_path / "neg.CDF", polarity="Negative Polarity")
    meta = CdfAiaReader().read_metadata(path)
    assert meta.acquisition.ionization_polarity == Polarity.NEGATIVE
    assert CdfAiaReader().read(path).scans.polarity == Polarity.NEGATIVE


def test_corrupted_netcdf_raises_corrupted_file_error(tmp_path):
    bad = tmp_path / "broken.CDF"
    bad.write_bytes(b"CDF\x01" + b"\x00" * 64)
    assert CdfAiaReader.can_read(bad) is True  # 魔数通过
    with pytest.raises(CorruptedFileError):
        CdfAiaReader().read(bad)
    with pytest.raises(CorruptedFileError):
        CdfAiaReader().read_metadata(bad)


def test_missing_required_variable_raises_corrupted_file_error(tmp_path):
    path = write_aia_fixture(tmp_path / "no_mass.CDF", include_mass_values=False)
    assert CdfAiaReader.can_read(path) is True
    with pytest.raises(CorruptedFileError, match="mass_values"):
        CdfAiaReader().read(path)
    with pytest.raises(CorruptedFileError, match="mass_values"):
        CdfAiaReader().read_metadata(path)


def test_missing_file_raises_source_file_not_found(tmp_path):
    missing = tmp_path / "missing.CDF"
    with pytest.raises(SourceFileNotFoundError):
        CdfAiaReader().read(missing)
    with pytest.raises(SourceFileNotFoundError):
        CdfAiaReader().read_metadata(missing)


# ---------------------------------------------------------------------------
# Part 2：真实数据集成测试（SN06 / SN08 / SN11）
# ---------------------------------------------------------------------------

RAW_DIR = Path(__file__).resolve().parents[1] / "raw datas" / "MTBLS866"

REAL_CASES = [
    # 文件名, 文件字节数, 数据点数, 最大 m/z, 采集时间（来自各文件 experiment_date_time_stamp）
    ("20150914-SN06.CDF", 9_445_456, 744_293, 599.40, datetime(2015, 9, 14, 15, 16, tzinfo=timezone(timedelta(hours=2)))),
    ("20150914-SN08.CDF", 8_718_592, 683_721, 599.30, datetime(2015, 9, 14, 16, 57, tzinfo=timezone(timedelta(hours=2)))),
    ("20150914-SN11.CDF", 7_700_716, 598_898, 592.20, datetime(2015, 9, 14, 14, 26, tzinfo=timezone(timedelta(hours=2)))),
]


@pytest.mark.parametrize(("name", "size", "points", "mz_max", "acquired"), REAL_CASES, ids=[c[0] for c in REAL_CASES])
def test_real_cdf_files(name, size, points, mz_max, acquired):
    path = RAW_DIR / name
    if not path.is_file():
        pytest.skip(f"真实数据不存在: {path}")

    assert CdfAiaReader.can_read(path) is True
    sample = read_sample(path)
    meta = sample.metadata

    # 溯源与解析器信息
    assert meta.source_file == name
    assert meta.source_format == DataFormat.CDF_AIA
    assert meta.file_size_bytes == size
    assert meta.file_sha256 is not None and len(meta.file_sha256) == 64
    assert meta.parser_name == "cdf_aia" and meta.parser_version == "1.0.0"

    # 实验与仪器信息
    assert meta.acquired_at == acquired
    assert meta.acquisition.method_name == "MS50_600_Gradient7"
    assert meta.acquisition.experiment_type == "Centroided Mass Spectrum"
    assert meta.acquisition.ionization_mode == "Electron Impact"
    assert meta.acquisition.ionization_polarity == Polarity.POSITIVE
    assert meta.instrument.name == "Gas Chromatograph"
    assert meta.instrument.manufacturer is None
    assert len(meta.raw_attributes) == 24

    # 规模与范围
    assert meta.scan_count == sample.scans.scan_count == 5208
    assert meta.point_count == points == len(sample.signals)
    assert meta.retention_time_start_s == pytest.approx(377.21, abs=0.05)
    assert meta.retention_time_end_s == pytest.approx(2331.49, abs=0.05)
    assert meta.mz_min == pytest.approx(50.1, abs=0.01)
    assert meta.mz_max == pytest.approx(mz_max, abs=0.05)

    # 扫描表 / 点表一致性（ParsedSample 构造时已做全局校验，这里抽查）
    scans, signals = sample.scans, sample.signals
    assert int(scans.point_count.sum()) == points
    assert scans.scan_number[0] == 0 and scans.scan_number[-1] == 5207
    assert scans.polarity == Polarity.POSITIVE
    assert signals.mass_values.dtype == np.float64 and signals.intensity_values.dtype == np.float64
    assert bool(np.all(np.isfinite(signals.mass_values))) and bool(np.all(np.isfinite(signals.intensity_values)))

    # TIC 色谱图 + 抽查首末扫描的谱图切片
    assert len(sample.chromatograms) == 1
    tic = sample.chromatograms[0]
    assert tic.kind == ChromatogramKind.TIC
    assert tic.retention_time_s.size == 5208 and tic.intensity.size == 5208
    for scan_index in (0, scans.scan_count - 1):
        mz, inten = sample.get_spectrum(scan_index)
        assert mz.size == int(scans.point_count[scan_index])
        assert bool(np.all(np.diff(mz) >= 0))  # 扫描内 m/z 升序
        assert float(inten.sum()) == pytest.approx(float(scans.total_intensity[scan_index]), rel=1e-6)

    # 三份文件实测 total_intensity == 强度之和，不应有 warning
    assert sample.peaks is None
    assert sample.warnings == []

    # read_metadata 快速路径与完整读取一致
    quick = read_sample_metadata(path)
    assert quick.file_sha256 == meta.file_sha256
    assert quick.scan_count == 5208 and quick.point_count == points
    assert quick.mz_max == meta.mz_max
