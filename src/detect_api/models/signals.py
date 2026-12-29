"""点级质谱数据模型。"""

from __future__ import annotations

import numpy as np
from pydantic import Field, model_validator

from detect_api.models.arrays import FloatArray
from detect_api.models.base import DetectModel


class SignalTable(DetectModel):
    """点级质谱数据（列式数组，两数组等长）。

    所有扫描的 (m/z, 强度) 数据点按扫描顺序首尾相接存放，
    通过 ScanTable 的 point_start / point_count 切出单个扫描的谱图。

    说明：AIA 中 time_values 对 GC-MS 全为填充值（约 9.97e36），故不保留。
    """

    mass_values: FloatArray = Field(description="质荷比 m/z（Th），以 float64 存储（源文件为 float32）")
    intensity_values: FloatArray = Field(description="强度（仪器原始单位，AIA 标注为 Arbitrary Intensity Units）")

    @model_validator(mode="after")
    def _check(self) -> "SignalTable":
        if self.mass_values.size != self.intensity_values.size:
            raise ValueError(
                f"mass_values 长度({self.mass_values.size}) 必须等于 intensity_values 长度({self.intensity_values.size})"
            )
        if self.mass_values.size and not (
            bool(np.all(np.isfinite(self.mass_values))) and bool(np.all(np.isfinite(self.intensity_values)))
        ):
            raise ValueError("mass_values / intensity_values 不能包含 NaN 或 Inf")
        return self

    def __len__(self) -> int:
        return int(self.mass_values.size)
