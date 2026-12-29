"""第 4 阶段结果组装（assembly.assemble_result / AnalysisResult）的测试。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from pydantic import ValidationError

from detect_api.assembly import (
    RESULT_SCHEMA_VERSION,
    AlgorithmInfo,
    AnalysisResult,
    SourceFileSummary,
    assemble_result,
    summarize_source_file,
)
from detect_api.models import AcquisitionInfo, DataFormat, Peak, RunMetadata, SignalData, SignalMetadata
from detect_api.processing import METHOD_NAME, METHOD_VERSION, PeakPickingConfig, pick_peaks

FIXED_TIME = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
ACQUIRED_AT = datetime(2015, 9, 15, 2, 59, 0, tzinfo=timezone(timedelta(hours=2)))
FAKE_SHA = hashlib.sha256(b"fake cdf content").hexdigest()


def make_signal() -> SignalData:
    y = [10.0, 20.0, 30.0, 100.0, 30.0, 20.0, 10.0, 10.0, 10.0, 10.0]
    return SignalData(
        metadata=SignalMetadata(
            sampling_rate_hz=1.0, x_unit="s", y_unit="a.u.", detector_type="Electron Multiplier"
        ),
        x_values=np.arange(len(y), dtype=float),
        y_values=y,
    )


def make_run_metadata(sha256: str | None = FAKE_SHA) -> RunMetadata:
    return RunMetadata(
        source_file="20150914-SN02.CDF",
        source_format=DataFormat.CDF_AIA,
        file_size_bytes=11501152,
        file_sha256=sha256,
        parsed_at=FIXED_TIME,
        parser_name="cdf_aia",
        parser_version="0.1.0",
        sample_name="SN02",
        acquired_at=ACQUIRED_AT,
        acquisition=AcquisitionInfo(method_name="MS50_600_Gradient7"),
        scan_count=0,
        point_count=0,
    )


def test_assemble_from_peak_table_and_file_path(tmp_path):
    # 磁盘上的“原始文件”（内容任意，测试只关心摘要计算）
    content = b"CDF\x01" + b"\x00" * 1000
    src = tmp_path / "20150914-SN02.CDF"
    src.write_bytes(content)

    sig = make_signal()
    cfg = PeakPickingConfig(
        sg_window_length=3, sg_polyorder=1, integration_signal="raw", min_height=50.0
    )
    table = pick_peaks(sig, cfg, signal_name="TIC")
    assert len(table.peaks) == 1

    # 直接传入 PeakTable：算法名 / 参数 / 信号名自动沿用
    res = assemble_result(sig, table, source=src, generated_at=FIXED_TIME)

    assert isinstance(res, AnalysisResult)
    assert res.schema_version == RESULT_SCHEMA_VERSION == "1.0.0"
    assert res.generated_at == FIXED_TIME
    assert res.signal_name == "TIC"
    assert res.algorithm.name == METHOD_NAME == "savgol_find_peaks_v1"
    assert res.algorithm.version == METHOD_VERSION == "1.0.0"
    assert res.algorithm.parameters == cfg.model_dump()
    assert res.peaks == table.peaks

    # 原始文件摘要
    assert res.source.file_name == "20150914-SN02.CDF"
    assert res.source.file_size_bytes == len(content)
    assert res.source.sha256 == hashlib.sha256(content).hexdigest()
    assert res.source.file_format is None
    assert res.source.acquired_at is None

    # 自动统计摘要
    assert res.summary.peak_count == 1
    assert res.summary.total_area == pytest.approx(table.peaks[0].area)
    assert res.summary.max_height == pytest.approx(table.peaks[0].height)


def test_analysis_result_serializes_to_json_for_fastapi():
    sig = make_signal()
    table = pick_peaks(sig, PeakPickingConfig(sg_window_length=3, sg_polyorder=1, integration_signal="raw"))
    res = assemble_result(sig, table, source=SourceFileSummary(file_name="x.cdf"), generated_at=FIXED_TIME)

    data = json.loads(res.model_dump_json())
    assert list(data) == [
        "schema_version",
        "generated_at",
        "source",
        "signal_name",
        "algorithm",
        "signal",
        "peaks",
        "summary",
    ]
    assert data["generated_at"].startswith("2026-12-29T12:00:00")
    assert data["source"] == {
        "file_name": "x.cdf",
        "file_format": None,
        "file_size_bytes": None,
        "sha256": None,
        "acquired_at": None,
        "sample_name": None,
        "method_name": None,
    }
    assert data["algorithm"]["name"] == METHOD_NAME
    assert data["algorithm"]["version"] == METHOD_VERSION
    assert data["signal"]["x_values"] == list(range(10))
    assert data["peaks"][0]["apex"] == 3.0
    assert data["summary"]["peak_count"] == 1
    assert data["summary"]["total_area"] == pytest.approx(data["peaks"][0]["area"])

    # FastAPI 响应模型的 JSON Schema（serialization 模式）可正常生成
    schema = AnalysisResult.model_json_schema(mode="serialization")
    assert "summary" in schema["properties"]
    assert schema["properties"]["peaks"]["type"] == "array"


def test_assemble_with_run_metadata_source_and_plain_peak_list():
    sig = make_signal()
    meta = make_run_metadata(FAKE_SHA)
    # 故意乱序、peak_id 不连续：组装时应按 apex 升序重排并重新编号 0..n-1
    peaks = [
        Peak(peak_id=5, start=2.0, end=4.0, apex=3.0, height=90.0, area=150.0),
        Peak(peak_id=9, start=0.0, end=1.0, apex=0.5, height=5.0, area=3.5),
    ]
    params = {"min_height": 50.0, "sg_window_length": 3, "clip": True, "mode": "raw", "empty": None}

    res = assemble_result(
        sig,
        peaks,
        source=meta,
        algorithm_name="custom_algo",
        algorithm_version="2.3.4",
        parameters=params,
        signal_name="EIC",
        generated_at=FIXED_TIME,
    )

    assert res.algorithm == AlgorithmInfo(name="custom_algo", version="2.3.4", parameters=params)
    assert res.signal_name == "EIC"

    # RunMetadata -> SourceFileSummary 字段映射
    assert res.source == SourceFileSummary(
        file_name="20150914-SN02.CDF",
        file_format=DataFormat.CDF_AIA,
        file_size_bytes=11501152,
        sha256=FAKE_SHA,
        acquired_at=ACQUIRED_AT,
        sample_name="SN02",
        method_name="MS50_600_Gradient7",
    )

    # 峰规范化：按 apex 升序，peak_id 连续
    assert [p.apex for p in res.peaks] == [0.5, 3.0]
    assert [p.peak_id for p in res.peaks] == [0, 1]
    assert res.summary.peak_count == 2
    assert res.summary.total_area == pytest.approx(153.5)
    assert res.summary.max_height == pytest.approx(90.0)


def test_missing_algorithm_name_raises():
    peak = Peak(peak_id=0, start=2.0, end=4.0, apex=3.0, height=90.0, area=150.0)
    with pytest.raises(ValueError):
        assemble_result(make_signal(), [peak], source=SourceFileSummary(file_name="x.cdf"))


def test_peak_outside_signal_range_raises_validation_error():
    bad = Peak(peak_id=0, start=-2.0, end=5.0, apex=1.0, height=10.0, area=5.0)
    with pytest.raises(ValidationError):
        assemble_result(
            make_signal(),
            [bad],
            source=SourceFileSummary(file_name="x.cdf"),
            algorithm_name="custom_algo",
        )


def test_analysis_result_rejects_non_contiguous_peak_ids():
    sig = make_signal()
    peak = Peak(peak_id=3, start=2.0, end=4.0, apex=3.0, height=90.0, area=150.0)
    with pytest.raises(ValidationError):
        AnalysisResult(
            schema_version=RESULT_SCHEMA_VERSION,
            generated_at=FIXED_TIME,
            source=SourceFileSummary(file_name="x.cdf"),
            signal_name="TIC",
            algorithm=AlgorithmInfo(name="custom_algo", version="1.0.0"),
            signal=sig,
            peaks=[peak],
        )


def test_empty_peaks_result():
    res = assemble_result(
        make_signal(),
        [],
        source=SourceFileSummary(file_name="x.cdf"),
        algorithm_name="custom_algo",
        generated_at=FIXED_TIME,
    )
    assert res.peaks == []
    assert res.summary.peak_count == 0
    assert res.summary.total_area == 0.0
    assert res.summary.max_height is None


def test_bad_parameters_type_raises():
    sig = make_signal()
    table = pick_peaks(sig, PeakPickingConfig(sg_window_length=3, sg_polyorder=1))
    with pytest.raises(TypeError):
        assemble_result(sig, table, source=SourceFileSummary(file_name="x.cdf"), parameters=123)  # type: ignore[arg-type]


def test_summarize_source_file_computes_hash_in_chunks_and_merges_metadata(tmp_path):
    path = tmp_path / "sample.CDF"
    content = b"hello cdf content"
    path.write_bytes(content)

    summary = summarize_source_file(path, metadata=make_run_metadata(), chunk_size=4)  # 4 字节一块，多轮读取
    assert summary.file_name == "sample.CDF"
    assert summary.file_size_bytes == len(content)
    assert summary.sha256 == hashlib.sha256(content).hexdigest()
    assert summary.file_format == DataFormat.CDF_AIA
    assert summary.acquired_at == ACQUIRED_AT
    assert summary.sample_name == "SN02"
    assert summary.method_name == "MS50_600_Gradient7"

    # 只有路径、没有元数据时：只填文件名 / 大小 / SHA-256
    plain = assemble_result(
        make_signal(),
        [],
        source=path,
        algorithm_name="custom_algo",
        generated_at=FIXED_TIME,
    ).source
    assert plain.file_format is None and plain.acquired_at is None and plain.sample_name is None
    assert plain.sha256 == hashlib.sha256(content).hexdigest()

    with pytest.raises(FileNotFoundError):
        summarize_source_file(tmp_path / "missing.CDF")
