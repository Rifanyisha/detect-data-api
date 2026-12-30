"""第 5 阶段业务编排：原始文件 -> 解析 -> SignalData(TIC) -> 寻峰 -> 组装。

与 HTTP 无关的纯 Python 流水线，既被路由调用，也可被脚本/测试直接复用。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from detect_api.assembly import AnalysisResult, assemble_result, summarize_source_file
from detect_api.processing import PeakPickingConfig, pick_peaks
from detect_api.readers import read_sample

DEFAULT_SIGNAL_NAME = "TIC"


def analyze_file(
    path: str | Path,
    config: PeakPickingConfig | None = None,
    *,
    signal_name: str = DEFAULT_SIGNAL_NAME,
    generated_at: datetime | None = None,
) -> AnalysisResult:
    """完整分析流水线。

    1. 原始数据读取：read_sample(path) -> ParsedSample（按魔数自动路由到对应读取器）
    2. 取色谱图转为通用信号 SignalData（默认 TIC；推导采样率、检测器类型）
    3. 寻峰积分：pick_peaks(signal, config) -> PeakTable
    4. 原始文件摘要：summarize_source_file(path, metadata)（大小 + SHA-256 + 采集信息）
    5. 结果组装：assemble_result(...) -> AnalysisResult

    异常：文件不存在/格式不支持/文件损坏分别抛
    SourceFileNotFoundError / UnsupportedFormatError / CorruptedFileError；
    参数或数据导致寻峰/组装失败抛 ValueError / pydantic.ValidationError。
    """
    p = Path(path)
    cfg = config or PeakPickingConfig()

    sample = read_sample(p)  # 1. 解析
    signal = sample.to_signal_data(signal_name)  # 2. TIC -> SignalData
    table = pick_peaks(signal, cfg, signal_name=signal_name)  # 3. 寻峰积分
    source = summarize_source_file(p, metadata=sample.metadata)  # 4. 可追溯摘要
    return assemble_result(signal, table, source=source, generated_at=generated_at)  # 5. 组装
