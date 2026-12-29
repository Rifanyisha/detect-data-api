"""扫描摘要表模型。"""

from __future__ import annotations

import numpy as np
from pydantic import Field, model_validator

from detect_api.models.arrays import FloatArray, IntArray
from detect_api.models.base import DetectModel
from detect_api.models.common import Polarity


class ScanTable(DetectModel):
    """全部扫描的摘要表（列式数组，各数组等长）。

    第 i 个扫描的质谱数据点位于 SignalTable 的
    [point_start[i], point_start[i] + point_count[i]) 区间。

    说明：AIA 的 mass_range_min（SN02 中恒为 0）、time_range_min/max（恒为 -9999）等
    字段不可靠，故不进入中间模型；需要时可由 signals 计算。
    """

    scan_number: IntArray = Field(description="仪器扫描序号（AIA actual_scan_number，从 0 起连续）")
    retention_time_s: FloatArray = Field(description="扫描采集时间（秒，AIA scan_acquisition_time）")
    total_intensity: FloatArray = Field(
        description="每次扫描的总离子流 TIC（AIA total_intensity；对 SN02 已验证等于该扫描强度之和）"
    )
    point_start: IntArray = Field(description="该扫描第一个数据点在 SignalTable 中的下标（AIA scan_index）")
    point_count: IntArray = Field(description="该扫描包含的数据点数（AIA point_count）")
    ms_level: int = Field(1, ge=1, description="质谱级数；GC-MS 全扫描为 1")
    polarity: Polarity = Field(Polarity.POSITIVE, description="该文件的电离极性")

    @model_validator(mode="after")
    def _check_columns(self) -> "ScanTable":
        n = int(self.scan_number.size)
        for name in ("retention_time_s", "total_intensity", "point_start", "point_count"):
            size = int(getattr(self, name).size)
            if size != n:
                raise ValueError(f"{name} 长度({size}) 与 scan_number 长度({n}) 不一致")
        if n == 0:
            return self
        if bool(np.any(self.point_start < 0)) or bool(np.any(self.point_count < 0)):
            raise ValueError("point_start / point_count 不能为负")
        if n > 1 and bool(np.any(np.diff(self.retention_time_s) < 0)):
            raise ValueError("retention_time_s 必须单调非递减")
        if n > 1 and bool(np.any(np.diff(self.point_start) < 0)):
            raise ValueError("point_start 必须单调非递减")
        return self

    @property
    def scan_count(self) -> int:
        return int(self.scan_number.size)

    @property
    def retention_time_min(self) -> np.ndarray:
        """保留时间（分钟），只读派生数组。"""
        return self.retention_time_s / 60.0
