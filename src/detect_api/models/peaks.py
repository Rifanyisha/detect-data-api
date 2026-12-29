"""寻峰积分结果模型（第 3 阶段的输出、第 4 阶段的输入）。"""

from __future__ import annotations

from pydantic import Field, model_validator

from detect_api.models.base import DetectModel


class Peak(DetectModel):
    """一个检出峰。所有时间单位为秒；面积为 强度×秒（按积分算法约定）。"""

    peak_id: int = Field(ge=0, description="峰序号（同一色谱图内唯一，按保留时间递增）")
    retention_time_s: float = Field(description="峰顶保留时间（秒）")
    start_time_s: float | None = Field(None, description="积分起点保留时间（秒）")
    end_time_s: float | None = Field(None, description="积分终点保留时间（秒）")
    height: float = Field(ge=0, description="峰高（基线校正后）")
    area: float = Field(ge=0, description="峰面积（基线校正后积分）")
    snr: float | None = Field(None, ge=0, description="信噪比 S/N")
    mz: float | None = Field(None, description="定量/特征离子 m/z；TIC 峰为 None")
    label: str | None = Field(None, description="注释名称（化合物匹配阶段填写）")

    @model_validator(mode="after")
    def _check_window(self) -> "Peak":
        if self.start_time_s is not None and self.end_time_s is not None:
            if self.start_time_s > self.end_time_s:
                raise ValueError("start_time_s 不能大于 end_time_s")
            if not (self.start_time_s <= self.retention_time_s <= self.end_time_s):
                raise ValueError("峰顶 retention_time_s 必须落在 [start_time_s, end_time_s] 内")
        return self


class PeakTable(DetectModel):
    """一次寻峰积分的结果：方法标识 + 参数快照 + 峰列表。"""

    chromatogram: str = Field("TIC", description="被寻峰的色谱图名称")
    method: str | None = Field(None, description="寻峰/积分方法标识，如 'tic_baseline_v1'")
    parameters: dict[str, float | int | str | bool] = Field(
        default_factory=dict, description="方法参数快照（如平滑窗口、峰阈值），便于结果复现"
    )
    peaks: list[Peak] = Field(default_factory=list)
