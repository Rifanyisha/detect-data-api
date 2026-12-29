"""第 4 阶段：结果组装与校验。

- result.AnalysisResult：统一分析结果模型（信号 + 峰列表 + 算法名称/版本/参数 + 原始文件摘要）
- assemble.assemble_result：组装函数（SignalData + Peak 列表/PeakTable + 来源 -> AnalysisResult）
- assemble.summarize_source_file：根据磁盘文件生成原始文件摘要（大小 + SHA-256）
"""

from detect_api.assembly.assemble import assemble_result, summarize_source_file
from detect_api.assembly.result import (
    RESULT_SCHEMA_VERSION,
    AlgorithmInfo,
    AnalysisResult,
    ResultSummary,
    SourceFileSummary,
)

__all__ = [
    "RESULT_SCHEMA_VERSION",
    "AlgorithmInfo",
    "AnalysisResult",
    "ResultSummary",
    "SourceFileSummary",
    "assemble_result",
    "summarize_source_file",
]
