"""寻峰积分参数配置（第 3 阶段）。

所有参数集中在 PeakPickingConfig 中，可整体传入 pick_peaks()，
并会以快照形式写入结果 PeakTable.parameters，保证结果可复现。
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from detect_api.models.base import DetectModel


class PeakPickingConfig(DetectModel):
    """寻峰与积分参数。

    约定：阈值类参数为 None 表示“不启用该过滤条件”；
    高度 / 显著度的单位与信号 y 轴一致，间距的单位与信号 x 轴一致。
    """

    # ---------- 平滑 ----------
    sg_window_length: int = Field(
        11,
        ge=3,
        description="Savitzky-Golay 平滑窗口长度（点数，必须为奇数；信号点数不足时会自动收缩）",
    )
    sg_polyorder: int = Field(
        3,
        ge=0,
        description="Savitzky-Golay 多项式阶数（必须小于窗口长度）；阶数越低曲线越光滑",
    )

    # ---------- 寻峰过滤条件 ----------
    min_height: float | None = Field(
        None,
        description="峰高阈值：平滑后曲线峰顶的最小绝对高度（y 单位）；None 表示不限制",
    )
    min_prominence: float | None = Field(
        None,
        ge=0,
        description="显著度（prominence）阈值：峰顶相对两侧谷底的最小高差（y 单位）；None 表示不限制",
    )
    min_distance_x: float | None = Field(
        None,
        ge=0,
        description=(
            "相邻峰顶的最小间距（x 轴单位，如秒）；None 表示不限制。"
            "内部按 x_values 的中位步长换算成采样点数，传给 scipy.signal.find_peaks 的 distance"
        ),
    )

    # ---------- 定量 ----------
    integration_signal: Literal["smoothed", "raw"] = Field(
        "smoothed",
        description="计算峰高与峰面积所用的信号：smoothed=平滑后曲线（默认，抗噪）；raw=原始信号",
    )
    clip_below_baseline: bool = Field(
        True,
        description="积分前是否把低于基线的数值截为 0（避免噪声凹陷拉低面积甚至使面积为负）",
    )

    @model_validator(mode="after")
    def _check(self) -> "PeakPickingConfig":
        if self.sg_window_length % 2 == 0:
            raise ValueError("sg_window_length 必须为奇数（Savitzky-Golay 窗口关于中心点对称）")
        if self.sg_polyorder >= self.sg_window_length:
            raise ValueError("sg_polyorder 必须小于 sg_window_length")
        return self
