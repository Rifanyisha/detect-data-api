"""第 4 阶段：对外结果模型 AnalysisResult 及其子模型。

AnalysisResult 回答三个问题：
    - 原始数据从哪来？      -> source（SourceFileSummary：文件名/格式/大小/SHA-256/采集时间…）
    - 用什么方法、什么参数？ -> algorithm（AlgorithmInfo：名称/版本号/参数快照）
    - 算出了什么？          -> signal + peaks + summary（自动统计）
"""

from __future__ import annotations

from pydantic import AwareDatetime, Field, computed_field, model_validator

from detect_api.models import DataFormat, DetectModel, Peak, RunMetadata, SignalData

# 结果模型版本号：AnalysisResult 结构发生破坏性变更时提升
RESULT_SCHEMA_VERSION = "1.0.0"


class SourceFileSummary(DetectModel):
    """原始文件摘要（可追溯）：回答“这份结果来自哪个文件”。"""

    file_name: str = Field(min_length=1, description="原始文件名（不含目录），如 '20150914-SN02.CDF'")
    file_format: DataFormat | None = Field(None, description="文件格式，如 DataFormat.CDF_AIA；未知为 None")
    file_size_bytes: int | None = Field(None, ge=0, description="文件字节数")
    sha256: str | None = Field(
        None,
        pattern=r"^[0-9a-f]{64}$",
        description="文件内容 SHA-256（小写十六进制，64 位）；未计算时为 None",
    )
    acquired_at: AwareDatetime | None = Field(None, description="仪器采集时间（带时区）")
    sample_name: str | None = Field(None, description="样品名")
    method_name: str | None = Field(None, description="采集方法/序列名，如 'MS50_600_Gradient7'")

    @classmethod
    def from_run_metadata(cls, metadata: RunMetadata) -> "SourceFileSummary":
        """从解析元数据 RunMetadata 中提取摘要字段。"""
        return cls(
            file_name=metadata.source_file,
            file_format=metadata.source_format,
            file_size_bytes=metadata.file_size_bytes,
            sha256=metadata.file_sha256,
            acquired_at=metadata.acquired_at,
            sample_name=metadata.sample_name,
            method_name=metadata.acquisition.method_name,
        )


class AlgorithmInfo(DetectModel):
    """算法信息：回答“这份结果是用什么方法、什么参数算出来的”。"""

    name: str = Field(min_length=1, description="算法标识，如 'savgol_find_peaks_v1'")
    version: str = Field(min_length=1, description="算法版本号（语义化版本），如 '1.0.0'")
    parameters: dict[str, float | int | str | bool | None] = Field(
        default_factory=dict, description="参数配置快照（如平滑窗口、峰高阈值、峰间距、显著度阈值）"
    )


class ResultSummary(DetectModel):
    """结果统计摘要（由 peaks 自动推导，随序列化一起输出）。"""

    peak_count: int = Field(ge=0, description="检出峰数量")
    total_area: float = Field(ge=0, description="所有峰积分面积之和")
    max_height: float | None = Field(None, ge=0, description="最高峰的峰高；无峰时为 None")


class AnalysisResult(DetectModel):
    """统一分析结果（第 4 阶段输出，可直接作为 FastAPI 响应模型）。

    = 输入信号 SignalData + 检出峰列表 peaks + 算法信息（名称/版本/参数）+ 原始文件摘要 source。
    summary 为根据 peaks 自动计算的统计摘要，无需手工传入，会随 model_dump_json() 一起输出。

    模型不变量（构造时自动校验）：
        - peaks 的 peak_id 依次为 0..n-1，且按 apex 升序排列；
        - 每个峰的积分区间 [start, end] 必须落在 signal 的 x 轴范围内。
    """

    schema_version: str = Field(RESULT_SCHEMA_VERSION, description="结果模型版本号；破坏性变更时提升")
    generated_at: AwareDatetime = Field(description="结果生成时间（带时区）")
    source: SourceFileSummary = Field(description="原始文件摘要（可追溯来源）")
    signal_name: str = Field(min_length=1, description="被分析的信号名称，如 'TIC'")
    algorithm: AlgorithmInfo = Field(description="算法名称、版本号与参数快照")
    signal: SignalData = Field(description="被分析的信号（x/y 数组 + 元数据）")
    peaks: list[Peak] = Field(
        default_factory=list, description="检出峰（peak_id 连续为 0..n-1，按 apex 升序）"
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> "AnalysisResult":
        n = len(self.peaks)
        if [p.peak_id for p in self.peaks] != list(range(n)):
            raise ValueError("peaks 的 peak_id 必须按顺序为 0..n-1（按 apex 升序排列）")

        apexes = [p.apex for p in self.peaks]
        if any(b < a for a, b in zip(apexes, apexes[1:])):
            raise ValueError("peaks 必须按 apex 升序排列")

        # 峰的积分区间不得超出信号 x 轴范围（给一点浮点相对容差）
        x_min = float(self.signal.x_values.min())
        x_max = float(self.signal.x_values.max())
        tol = 1e-9 * max(x_max - x_min, 1.0)
        for p in self.peaks:
            if p.start < x_min - tol or p.end > x_max + tol:
                raise ValueError(
                    f"峰 {p.peak_id} 的积分区间 [{p.start}, {p.end}] 超出信号 x 轴范围 [{x_min}, {x_max}]"
                )
        return self

    @computed_field(return_type=ResultSummary)
    @property
    def summary(self) -> ResultSummary:
        """统计摘要：峰数、总峰面积、最大峰高（自动计算，随 JSON 输出）。"""
        heights = [p.height for p in self.peaks]
        return ResultSummary(
            peak_count=len(self.peaks),
            total_area=float(sum(p.area for p in self.peaks)),
            max_height=max(heights) if heights else None,
        )
