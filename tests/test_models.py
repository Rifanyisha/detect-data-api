"""统一中间模型（第 1 阶段）的校验测试。"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pytest
from pydantic import ValidationError

from detect_api.models import (
    Chromatogram,
    ChromatogramKind,
    DataFormat,
    ParsedSample,
    Peak,
    Polarity,
    RunMetadata,
    ScanTable,
    SignalData,
    SignalMetadata,
    SignalTable,
)


def make_metadata(scan_count: int = 2, point_count: int = 5) -> RunMetadata:
    return RunMetadata(
        source_file="20150914-SN02.CDF",
        source_format=DataFormat.CDF_AIA,
        parsed_at=datetime.now(timezone.utc),
        parser_name="cdf_aia",
        parser_version="0.1.0",
        scan_count=scan_count,
        point_count=point_count,
    )


def make_sample() -> ParsedSample:
    scans = ScanTable(
        scan_number=[0, 1],
        retention_time_s=[377.2, 377.6],
        total_intensity=[1000.0, 1500.0],
        point_start=[0, 2],
        point_count=[2, 3],
        polarity=Polarity.POSITIVE,
    )
    signals = SignalTable(
        mass_values=[50.1, 51.1, 50.1, 51.1, 52.1],
        intensity_values=[400.0, 600.0, 500.0, 600.0, 400.0],
    )
    tic = Chromatogram(
        name="TIC",
        kind=ChromatogramKind.TIC,
        retention_time_s=scans.retention_time_s,
        intensity=scans.total_intensity,
    )
    return ParsedSample(metadata=make_metadata(), scans=scans, signals=signals, chromatograms=[tic])


def test_valid_sample_is_constructed():
    sample = make_sample()
    assert sample.schema_version == "0.1.0"
    assert sample.peaks is None
    assert isinstance(sample.signals.mass_values, np.ndarray)
    assert sample.signals.mass_values.dtype == np.float64
    assert isinstance(sample.scans.scan_number, np.ndarray)
    assert sample.scans.scan_number.dtype == np.int64
    assert sample.scans.scan_count == 2
    np.testing.assert_allclose(sample.scans.retention_time_min, [377.2 / 60, 377.6 / 60])


def test_get_spectrum_slices_points_by_scan():
    sample = make_sample()
    mz, inten = sample.get_spectrum(1)
    np.testing.assert_allclose(mz, [50.1, 51.1, 52.1])
    np.testing.assert_allclose(inten, [500.0, 600.0, 400.0])
    with pytest.raises(IndexError):
        sample.get_spectrum(2)


def test_signal_arrays_must_have_equal_length():
    with pytest.raises(ValidationError):
        SignalTable(mass_values=[50.1, 51.1], intensity_values=[100.0])


def test_signal_arrays_reject_non_finite():
    with pytest.raises(ValidationError):
        SignalTable(mass_values=[50.1, float("nan")], intensity_values=[100.0, 1.0])


def test_scan_columns_must_have_equal_length():
    with pytest.raises(ValidationError):
        ScanTable(
            scan_number=[0, 1],
            retention_time_s=[377.2],
            total_intensity=[1000.0, 1500.0],
            point_start=[0, 2],
            point_count=[2, 3],
        )


def test_retention_time_must_be_non_decreasing():
    with pytest.raises(ValidationError):
        ScanTable(
            scan_number=[0, 1],
            retention_time_s=[377.6, 377.2],
            total_intensity=[1000.0, 1500.0],
            point_start=[0, 2],
            point_count=[2, 3],
        )


def test_scans_must_cover_signals_exactly():
    # point_count 之和 4 != 数据点数 5
    scans = ScanTable(
        scan_number=[0, 1],
        retention_time_s=[377.2, 377.6],
        total_intensity=[1000.0, 1500.0],
        point_start=[0, 2],
        point_count=[2, 2],
    )
    signals = SignalTable(mass_values=[50.1] * 5, intensity_values=[1.0] * 5)
    with pytest.raises(ValidationError):
        ParsedSample(metadata=make_metadata(), scans=scans, signals=signals)


def test_metadata_counts_must_match_tables():
    sample = make_sample()
    with pytest.raises(ValidationError):
        ParsedSample(
            metadata=make_metadata(scan_count=3, point_count=5),
            scans=sample.scans,
            signals=sample.signals,
        )
    with pytest.raises(ValidationError):
        ParsedSample(
            metadata=make_metadata(scan_count=2, point_count=4),
            scans=sample.scans,
            signals=sample.signals,
        )


def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        SignalTable(mass_values=[50.1], intensity_values=[1.0], time_values=[0.0])


def test_chromatogram_axes_must_match():
    with pytest.raises(ValidationError):
        Chromatogram(
            kind=ChromatogramKind.TIC,
            retention_time_s=[377.2, 377.6],
            intensity=[1000.0],
        )


def test_peak_window_contains_apex():
    peak = Peak(peak_id=0, start=379.0, end=381.0, apex=380.0, height=10.0, area=20.0)
    assert peak.area == 20.0
    assert peak.width == pytest.approx(2.0)
    with pytest.raises(ValidationError):
        Peak(peak_id=0, start=379.0, end=381.0, apex=382.0, height=10.0, area=20.0)
    with pytest.raises(ValidationError):
        Peak(peak_id=0, start=382.0, end=381.0, apex=381.5, height=10.0, area=20.0)
    with pytest.raises(ValidationError):
        Peak(peak_id=0, start=379.0, end=381.0, apex=380.0, height=-1.0, area=20.0)


def make_signal() -> SignalData:
    return SignalData(
        metadata=SignalMetadata(
            sampling_rate_hz=2.667, x_unit="s", y_unit="a.u.", detector_type="Electron Multiplier"
        ),
        x_values=np.array([377.201, 377.576, 377.952, 378.328]),
        y_values=[468744.0, 538614.0, 525287.0, 700000.0],
    )


def test_signal_data_accepts_numpy_array_or_list():
    sig = make_signal()
    assert isinstance(sig.x_values, np.ndarray)
    assert isinstance(sig.y_values, np.ndarray)
    assert sig.x_values.dtype == np.float64 and sig.y_values.dtype == np.float64
    assert sig.sample_count == 4
    assert sig.metadata.sampling_rate_hz == 2.667
    assert sig.metadata.detector_type == "Electron Multiplier"


def test_signal_data_rejects_bad_series():
    meta = SignalMetadata(x_unit="s", y_unit="a.u.")
    with pytest.raises(ValidationError):
        SignalData(metadata=meta, x_values=[1.0, 2.0], y_values=[1.0])
    with pytest.raises(ValidationError):
        SignalData(metadata=meta, x_values=[], y_values=[])
    with pytest.raises(ValidationError):
        SignalData(metadata=meta, x_values=[1.0, 2.0], y_values=[1.0, float("nan")])
    with pytest.raises(ValidationError):
        SignalMetadata(sampling_rate_hz=0, x_unit="s", y_unit="a.u.")
    with pytest.raises(ValidationError):
        SignalMetadata(x_unit="", y_unit="a.u.")


def test_signal_data_serializes_to_json():
    data = json.loads(make_signal().to_json())
    assert data == {
        "metadata": {
            "sampling_rate_hz": 2.667,
            "x_unit": "s",
            "y_unit": "a.u.",
            "detector_type": "Electron Multiplier",
        },
        "x_values": [377.201, 377.576, 377.952, 378.328],
        "y_values": [468744.0, 538614.0, 525287.0, 700000.0],
    }
    assert json.loads(make_signal().model_dump_json()) == data


def test_signal_model_json_schema_for_fastapi_response():
    # FastAPI 响应模型使用 serialization 模式的 JSON Schema
    schema = SignalData.model_json_schema(mode="serialization")
    assert schema["properties"]["x_values"]["type"] == "array"
    assert schema["properties"]["x_values"]["items"]["type"] == "number"
    assert schema["properties"]["metadata"]["$ref"].endswith("SignalMetadata")


def test_model_dump_json_serializes_arrays_as_lists():
    data = json.loads(make_sample().model_dump_json())
    assert data["signals"]["mass_values"] == [50.1, 51.1, 50.1, 51.1, 52.1]
    assert data["scans"]["scan_number"] == [0, 1]
    assert data["chromatograms"][0]["kind"] == "TIC"
    assert data["metadata"]["source_format"] == "cdf_aia"
