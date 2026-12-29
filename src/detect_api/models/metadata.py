"""元数据模型：仪器信息、采集条件、单次进样的元数据。"""

from __future__ import annotations

from pydantic import AwareDatetime, Field

from detect_api.models.base import DetectModel
from detect_api.models.common import DataFormat, Polarity


class InstrumentInfo(DetectModel):
    """仪器信息。字段为 None 表示原始文件未提供（例如 AIA 的 instrument_mfr 为空）。"""

    name: str | None = Field(None, description="仪器/部件名称，如 AIA instrument_name（'Gas Chromatograph'）")
    manufacturer: str | None = Field(None, description="厂商，如 AIA instrument_mfr")
    model: str | None = Field(None, description="型号，如 AIA instrument_model")
    serial_number: str | None = Field(None, description="序列号，如 AIA instrument_serial_no")
    software_version: str | None = None
    firmware_version: str | None = None
    comments: str | None = None


class AcquisitionInfo(DetectModel):
    """采集条件摘要（来自文件头 / 方法描述）。"""

    experiment_type: str | None = Field(None, description="实验类型，如 'Centroided Mass Spectrum'")
    method_name: str | None = Field(
        None, description="采集方法/序列名，如 AIA external_file_ref_0（'MS50_600_Gradient7'）"
    )
    ionization_mode: str | None = Field(None, description="电离方式，如 'Electron Impact'")
    ionization_polarity: Polarity = Field(Polarity.UNKNOWN, description="电离极性")
    scan_function: str | None = Field(None, description="扫描功能，如 'Mass Scan'")
    detector_type: str | None = Field(None, description="检测器类型，如 'Electron Multiplier'")


class RunMetadata(DetectModel):
    """一次进样（一个原始文件）的元数据：解析溯源 + 实验信息 + 数据范围摘要。"""

    # --- 来源与解析溯源 ---
    source_file: str = Field(description="源文件名（不含目录），如 '20150914-SN02.CDF'")
    source_format: DataFormat
    file_size_bytes: int | None = Field(None, ge=0)
    file_sha256: str | None = Field(None, description="源文件 SHA-256（小写十六进制），用于溯源与缓存键")
    parsed_at: AwareDatetime = Field(description="解析时间（带时区）")
    parser_name: str = Field(description="解析器实现名，如 'cdf_aia'")
    parser_version: str = Field(description="解析器版本，如 '0.1.0'")

    # --- 实验信息 ---
    sample_name: str | None = Field(None, description="样品名（文件头未提供则为 None）")
    acquired_at: AwareDatetime | None = Field(None, description="仪器采集时间（带时区）")
    acquisition: AcquisitionInfo = Field(default_factory=AcquisitionInfo)
    instrument: InstrumentInfo = Field(default_factory=InstrumentInfo)

    # --- 数据范围摘要（不必加载谱图数组即可了解数据规模）---
    scan_count: int = Field(ge=0, description="扫描总数")
    point_count: int = Field(ge=0, description="质谱数据点总数")
    retention_time_start_s: float | None = Field(None, description="首个扫描的保留时间（秒）")
    retention_time_end_s: float | None = Field(None, description="最后一个扫描的保留时间（秒）")
    mz_min: float | None = Field(None, description="所有扫描中的最小 m/z")
    mz_max: float | None = Field(None, description="所有扫描中的最大 m/z")

    # --- 原始全局属性（无损保留）---
    raw_attributes: dict[str, str | int | float] = Field(
        default_factory=dict, description="原始文件的全局属性/头信息，键名保持文件原样"
    )
