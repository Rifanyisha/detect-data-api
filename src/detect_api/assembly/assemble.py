"""第 4 阶段：结果组装函数。

把 第 3 阶段的输出（SignalData + Peak 列表 / PeakTable）与
算法版本号、参数配置、原始文件摘要 组装成统一的 AnalysisResult。
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from detect_api.assembly.result import (
    RESULT_SCHEMA_VERSION,
    AlgorithmInfo,
    AnalysisResult,
    SourceFileSummary,
)
from detect_api.models import Peak, PeakTable, RunMetadata, SignalData
from detect_api.processing import METHOD_VERSION, PeakPickingConfig

ParameterValue = float | int | str | bool | None


def summarize_source_file(
    path: str | Path,
    *,
    metadata: RunMetadata | None = None,
    chunk_size: int = 1 << 20,
) -> SourceFileSummary:
    """根据磁盘上的原始文件生成可追溯摘要：文件名、大小、SHA-256。

    - SHA-256 分块读取计算（默认 1 MiB/块），不会把大文件整体读入内存；
    - 若同时给出 RunMetadata，则用其中的格式、采集时间、样品名、方法名补齐摘要；
    - 若给出 metadata 且其 file_sha256 已有值，以现场计算的值为准（与磁盘内容一致）。
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"原始文件不存在: {p}")

    digest = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)

    return SourceFileSummary(
        file_name=p.name,
        file_format=metadata.source_format if metadata is not None else None,
        file_size_bytes=p.stat().st_size,
        sha256=digest.hexdigest(),
        acquired_at=metadata.acquired_at if metadata is not None else None,
        sample_name=metadata.sample_name if metadata is not None else None,
        method_name=metadata.acquisition.method_name if metadata is not None else None,
    )


def _normalize_parameters(
    parameters: PeakPickingConfig | Mapping[str, ParameterValue] | None,
) -> dict[str, ParameterValue]:
    """把参数配置统一成可 JSON 序列化的 dict 快照。"""
    if parameters is None:
        return {}
    if isinstance(parameters, PeakPickingConfig):
        return parameters.model_dump()
    if isinstance(parameters, Mapping):
        return {str(k): v for k, v in parameters.items()}
    raise TypeError("parameters 必须是 PeakPickingConfig、Mapping 或 None")


def _normalize_peaks(peaks: Sequence[Peak]) -> list[Peak]:
    """按 apex 升序排列并重新连续编号 peak_id = 0..n-1（保证 AnalysisResult 的不变量）。"""
    ordered = sorted(peaks, key=lambda p: (p.apex, p.start))
    return [p.model_copy(update={"peak_id": i}) for i, p in enumerate(ordered)]


def assemble_result(
    signal: SignalData,
    peaks: Sequence[Peak] | PeakTable,
    *,
    source: SourceFileSummary | RunMetadata | str | Path,
    algorithm_name: str | None = None,
    algorithm_version: str = METHOD_VERSION,
    parameters: PeakPickingConfig | Mapping[str, ParameterValue] | None = None,
    signal_name: str | None = None,
    generated_at: datetime | None = None,
) -> AnalysisResult:
    """组装并校验 AnalysisResult。

    参数
    ----
    signal : SignalData
        被分析的信号（x_values / y_values + 元数据）。
    peaks : Sequence[Peak] | PeakTable
        检出峰列表；也可直接传第 3 阶段 pick_peaks 的返回值 PeakTable，
        此时默认沿用其 method / parameters / chromatogram（显式传参可覆盖）。
        传入的峰会被按 apex 升序重排并重新编号 peak_id。
    source : SourceFileSummary | RunMetadata | str | Path
        原始文件摘要来源：
        - SourceFileSummary：直接使用；
        - RunMetadata：由解析元数据映射生成摘要；
        - 文件路径：现场计算文件大小与 SHA-256。
    algorithm_name : str | None
        算法标识；None 时取 PeakTable.method，两者都没有则报错。
    algorithm_version : str
        算法版本号，默认取 processing.METHOD_VERSION。
    parameters : PeakPickingConfig | Mapping | None
        参数配置；传 PeakPickingConfig 会转成 dict 快照；None 时取 PeakTable.parameters。
    signal_name : str | None
        信号名称（如 "TIC"）；None 时取 PeakTable.chromatogram，再兜底 "signal"。
    generated_at : datetime | None
        结果生成时间（须带时区）；None 时取当前 UTC 时间（测试可传固定值）。

    返回
    ----
    AnalysisResult
        已完成一致性校验（peak_id 连续、apex 升序、积分区间不超出信号范围等）。

    异常
    ----
    ValueError / TypeError
        缺少算法名称、source / parameters 类型不合法等；
    pydantic.ValidationError
        峰区间超出信号 x 轴范围等模型不变量被破坏时。
    """
    table: PeakTable | None = peaks if isinstance(peaks, PeakTable) else None
    peak_list: Sequence[Peak] = table.peaks if table is not None else peaks

    # ---- 1. 算法信息：名称 + 版本号 + 参数快照 ----
    name = algorithm_name or (table.method if table is not None else None)
    if not name:
        raise ValueError("缺少算法名称：请传入 algorithm_name，或直接传入 pick_peaks 返回的 PeakTable")
    raw_params = parameters if parameters is not None else (table.parameters if table is not None else None)
    algorithm = AlgorithmInfo(name=name, version=algorithm_version, parameters=_normalize_parameters(raw_params))

    # ---- 2. 原始文件摘要（可追溯）----
    if isinstance(source, SourceFileSummary):
        source_summary = source
    elif isinstance(source, RunMetadata):
        source_summary = SourceFileSummary.from_run_metadata(source)
    elif isinstance(source, (str, Path)):
        source_summary = summarize_source_file(source)
    else:
        raise TypeError("source 必须是 SourceFileSummary、RunMetadata 或文件路径")

    # ---- 3. 信号名称 + 峰规范化（apex 升序、peak_id 0..n-1）----
    sig_name = signal_name or (table.chromatogram if table is not None else None) or "signal"
    normalized_peaks = _normalize_peaks(peak_list)

    # ---- 4. 组装；不变量与 summary 由 AnalysisResult 模型自动校验/计算 ----
    return AnalysisResult(
        schema_version=RESULT_SCHEMA_VERSION,
        generated_at=generated_at or datetime.now(timezone.utc),
        source=source_summary,
        signal_name=sig_name,
        algorithm=algorithm,
        signal=signal,
        peaks=normalized_peaks,
    )
