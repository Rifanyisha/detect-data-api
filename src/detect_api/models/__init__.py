"""统一中间模型（第 1 阶段产出）。

顶层对象是 ParsedSample；单位约定：带 _s 后缀的字段一律为秒，m/z 为 Th，强度为仪器原始单位。
"""

from detect_api.models.arrays import FloatArray, IntArray
from detect_api.models.base import DetectModel
from detect_api.models.chromatogram import Chromatogram
from detect_api.models.common import SCHEMA_VERSION, ChromatogramKind, DataFormat, Polarity
from detect_api.models.metadata import AcquisitionInfo, InstrumentInfo, RunMetadata
from detect_api.models.peaks import Peak, PeakTable
from detect_api.models.sample import ParsedSample
from detect_api.models.scans import ScanTable
from detect_api.models.signal import SignalData, SignalMetadata
from detect_api.models.signals import SignalTable

__all__ = [
    "SCHEMA_VERSION",
    "AcquisitionInfo",
    "Chromatogram",
    "ChromatogramKind",
    "DataFormat",
    "DetectModel",
    "FloatArray",
    "IntArray",
    "InstrumentInfo",
    "ParsedSample",
    "Peak",
    "PeakTable",
    "Polarity",
    "RunMetadata",
    "ScanTable",
    "SignalData",
    "SignalMetadata",
    "SignalTable",
]
