"""寻峰积分结果模型（第 3 阶段的输出、第 4 阶段的输入）。"""

from __future__ import annotations

from pydantic import Field, model_validator

from detect_api.models.base import DetectModel


class Peak(DetectModel):
    """一个检出峰：起点、终点、峰顶、峰高、积分面积。

    start / end / apex 是峰在对应 SignalData 的 x 轴上的位置，
    单位与该 SignalData.metadata.x_unit 一致（如秒、分钟或 m/z）。
    """

    peak_id: int = Field(ge=0, description="峰序号（同一信号内唯一，按 apex 递增）")
    start: float = Field(description="积分起点（x 轴坐标）")
    end: float = Field(description="积分终点（x 轴坐标）")
    apex: float = Field(description="峰顶位置（x 轴坐标，如保留时间）")
    height: float = Field(ge=0, description="峰高（基线校正后）")
    area: float = Field(ge=0, description="积分面积（基线校正后）")
    snr: float | None = Field(None, ge=0, description="信噪比 S/N")
    mz: float | None = Field(None, description="定量/特征离子 m/z；非 EIC 峰为 None")
    label: str | None = Field(None, description="注释名称（化合物匹配阶段填写）")

    @model_validator(mode="after")
    def _check_window(self) -> "Peak":
        if self.start > self.end:
            raise ValueError("start 不能大于 end")
        if not (self.start <= self.apex <= self.end):
            raise ValueError("峰顶 apex 必须落在 [start, end] 内")
        return self

    @property
    def width(self) -> float:
        """峰宽 = end - start（x 轴单位）。"""
        return self.end - self.start


class PeakTable(DetectModel):
    """一次寻峰积分的结果：方法标识 + 参数快照 + 峰列表。"""

    chromatogram: str = Field("TIC", description="被寻峰的信号/色谱图名称")
    method: str | None = Field(None, description="寻峰/积分方法标识，如 'tic_baseline_v1'")
    parameters: dict[str, float | int | str | bool | None] = Field(
        default_factory=dict, description="方法参数快照（如平滑窗口、峰阈值），便于结果复现"
    )
    peaks: list[Peak] = Field(default_factory=list)
