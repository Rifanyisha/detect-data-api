"""通用一维信号模型：SignalData（元数据 + x/y 序列）。

与 Chromatogram 的区别：Chromatogram 是“色谱图”这一领域对象（TIC / EIC），
字段固定为保留时间-强度；SignalData 是任意检测器的一维信号，
x/y 轴单位写在元数据里，可直接用于寻峰积分（第 3 阶段）或 FastAPI 返回。
"""

from __future__ import annotations

import numpy as np
from pydantic import Field, model_validator

from detect_api.models.arrays import FloatArray
from detect_api.models.base import DetectModel


class SignalMetadata(DetectModel):
    """信号元数据：采样率、坐标轴单位、检测器类型。"""

    sampling_rate_hz: float | None = Field(
        None, gt=0, description="采样率（Hz）：每秒采样点数；仅等间隔采样时有效，未知或不等间隔时为 None"
    )
    x_unit: str = Field(min_length=1, description="x 轴单位，如 's'（保留时间秒）、'min'、'm/z'")
    y_unit: str = Field(min_length=1, description="y 轴单位，如 'a.u.'（任意强度单位）、'counts'")
    detector_type: str | None = Field(
        None, description="检测器类型，如 'Electron Multiplier'（电子倍增器）、'FID'、'TCD'"
    )


class SignalData(DetectModel):
    """通用一维信号：元数据 + 核心数据 (x_values, y_values)。

    - x_values / y_values 接受 numpy 一维数组或 Python list，校验后统一存为 float64 ndarray；
    - 两序列必须等长、非空、不含 NaN / Inf；
    - JSON 序列化（model_dump_json / FastAPI 响应）时，数组自动输出为 JSON 数组 list[float]。

    示例::

        sig = SignalData(
            metadata=SignalMetadata(
                sampling_rate_hz=2.667, x_unit="s", y_unit="a.u.", detector_type="Electron Multiplier"
            ),
            x_values=np.array([377.201, 377.576]),
            y_values=[468744.0, 538614.0],
        )
        sig.model_dump_json()
        # {"metadata": {...}, "x_values": [377.201, 377.576], "y_values": [468744.0, 538614.0]}
    """

    metadata: SignalMetadata
    x_values: FloatArray = Field(description="x 轴数值（如保留时间、m/z、波数），与 y_values 等长")
    y_values: FloatArray = Field(description="y 轴数值（信号强度），与 x_values 等长")

    @model_validator(mode="after")
    def _check_series(self) -> "SignalData":
        if self.x_values.size != self.y_values.size:
            raise ValueError(f"x_values 长度({self.x_values.size}) 必须等于 y_values 长度({self.y_values.size})")
        if self.x_values.size == 0:
            raise ValueError("x_values / y_values 不能为空")
        if not (bool(np.all(np.isfinite(self.x_values))) and bool(np.all(np.isfinite(self.y_values)))):
            raise ValueError("x_values / y_values 不能包含 NaN 或 Inf")
        return self

    @property
    def sample_count(self) -> int:
        """采样点数（= len(x_values) = len(y_values)）。"""
        return int(self.x_values.size)

    def to_json(self) -> str:
        """序列化为 JSON 字符串（FastAPI 直接返回模型对象即可，无需手动调用）。"""
        return self.model_dump_json()
