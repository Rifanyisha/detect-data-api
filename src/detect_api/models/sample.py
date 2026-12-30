"""统一中间模型顶层对象。"""

from __future__ import annotations

import numpy as np
from pydantic import Field, model_validator

from detect_api.models.base import DetectModel
from detect_api.models.chromatogram import Chromatogram
from detect_api.models.common import SCHEMA_VERSION
from detect_api.models.metadata import RunMetadata
from detect_api.models.peaks import PeakTable
from detect_api.models.scans import ScanTable
from detect_api.models.signal import SignalData, SignalMetadata
from detect_api.models.signals import SignalTable


class ParsedSample(DetectModel):
    """统一中间模型（顶层）：一个原始文件 -> 一个 ParsedSample。

    数据流：
        RawDataReader.read()  -->  ParsedSample（本模型，peaks 为 None）
        第 3 阶段 processing    -->  读取 scans / signals，填充 peaks
        第 4 阶段 assembly      -->  组织为对外响应结构并校验
        第 5 阶段 api           -->  FastAPI 序列化为 JSON 响应
    """

    schema_version: str = Field(SCHEMA_VERSION, description="中间模型版本号；破坏性变更时提升")
    metadata: RunMetadata
    scans: ScanTable
    signals: SignalTable
    chromatograms: list[Chromatogram] = Field(
        default_factory=list, description="由读取器直接给出的色谱图（至少包含 TIC）"
    )
    peaks: PeakTable | None = Field(None, description="寻峰积分结果（第 3 阶段填充；第 1 阶段为 None）")
    warnings: list[str] = Field(default_factory=list, description="解析过程中的非致命问题（如某字段为填充值）")

    @model_validator(mode="after")
    def _check_alignment(self) -> "ParsedSample":
        scans, signals = self.scans, self.signals
        n_points = len(signals)
        n_scans = scans.scan_count

        if n_scans == 0:
            if n_points != 0:
                raise ValueError("无扫描时 signals 必须为空")
        else:
            ends = scans.point_start + scans.point_count
            if int(ends.max()) > n_points:
                raise ValueError(f"扫描数据区间越界：最大结束下标 {int(ends.max())} > 数据点数 {n_points}")
            if int(scans.point_start[0]) != 0:
                raise ValueError("首个扫描的 point_start 必须为 0")
            if int(scans.point_count.sum()) != n_points:
                raise ValueError(
                    f"point_count 之和({int(scans.point_count.sum())}) 必须等于数据点数({n_points})"
                )
            if n_scans > 1 and not np.array_equal(scans.point_start[1:], ends[:-1]):
                raise ValueError("各扫描在 signals 中必须首尾相接（point_start[i+1] == point_start[i] + point_count[i]）")

        if self.metadata.scan_count != n_scans:
            raise ValueError(f"metadata.scan_count({self.metadata.scan_count}) 与 scans({n_scans}) 不一致")
        if self.metadata.point_count != n_points:
            raise ValueError(f"metadata.point_count({self.metadata.point_count}) 与 signals({n_points}) 不一致")
        return self

    def get_spectrum(self, scan_index: int) -> tuple[np.ndarray, np.ndarray]:
        """取第 scan_index 个扫描（0 起，按文件内顺序）的 (m/z, 强度) 只读视图。"""
        n = self.scans.scan_count
        if not 0 <= scan_index < n:
            raise IndexError(f"scan_index 超出范围: {scan_index}（共 {n} 个扫描）")
        start = int(self.scans.point_start[scan_index])
        count = int(self.scans.point_count[scan_index])
        return (
            self.signals.mass_values[start : start + count],
            self.signals.intensity_values[start : start + count],
        )

    def to_signal_data(self, name: str | None = None) -> SignalData:
        """把指定色谱图（默认取第一张，即 TIC）转换为通用信号 SignalData，供寻峰积分使用。

        - x_values = 色谱图保留时间（秒），y_values = 强度；
        - sampling_rate_hz 由 x 轴中位步长推导（1 / median(dx)），无法推导时为 None；
        - x_unit = "s"，y_unit = "a.u."（AIA 的 Arbitrary Intensity Units）；
        - detector_type 取自 metadata.acquisition.detector_type（如 'Electron Multiplier'）。
        """
        if not self.chromatograms:
            raise ValueError("ParsedSample 中没有色谱图，无法转换为 SignalData")
        if name is None:
            chrom = self.chromatograms[0]
        else:
            matches = [c for c in self.chromatograms if c.name == name]
            if not matches:
                available = [c.name for c in self.chromatograms]
                raise ValueError(f"未找到名为 {name!r} 的色谱图（现有: {available}）")
            chrom = matches[0]

        rt = chrom.retention_time_s
        sampling_rate_hz: float | None = None
        if rt.size >= 2:
            dx = float(np.median(np.diff(rt)))
            if dx > 0:
                sampling_rate_hz = 1.0 / dx

        return SignalData(
            metadata=SignalMetadata(
                sampling_rate_hz=sampling_rate_hz,
                x_unit="s",
                y_unit="a.u.",
                detector_type=self.metadata.acquisition.detector_type,
            ),
            x_values=rt,
            y_values=chrom.intensity,
        )
