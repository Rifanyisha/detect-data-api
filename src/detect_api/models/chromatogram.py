"""色谱图模型。"""

from __future__ import annotations

import numpy as np
from pydantic import Field, model_validator

from detect_api.models.arrays import FloatArray
from detect_api.models.base import DetectModel
from detect_api.models.common import ChromatogramKind


class Chromatogram(DetectModel):
    """一张色谱图：保留时间轴 + 强度轴。TIC / EIC 等都用这个结构表示。"""

    name: str = Field("TIC", description="色谱图名称，如 'TIC'、'EIC m/z 73'")
    kind: ChromatogramKind
    mz_range: tuple[float, float] | None = Field(
        None, description="EIC 的 m/z 提取窗口 (下限, 上限)；TIC 为 None"
    )
    retention_time_s: FloatArray = Field(description="保留时间（秒），与 intensity 等长")
    intensity: FloatArray = Field(description="强度，与 retention_time_s 等长")

    @model_validator(mode="after")
    def _check_axes(self) -> "Chromatogram":
        if self.retention_time_s.size != self.intensity.size:
            raise ValueError(
                f"retention_time_s 长度({self.retention_time_s.size}) 必须等于 intensity 长度({self.intensity.size})"
            )
        if self.retention_time_s.size > 1 and bool(np.any(np.diff(self.retention_time_s) < 0)):
            raise ValueError("retention_time_s 必须单调非递减")
        return self
