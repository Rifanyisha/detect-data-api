"""第 3 阶段寻峰积分（processing.pick_peaks）的测试。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from detect_api.models import PeakTable, SignalData, SignalMetadata
from detect_api.processing import PeakPickingConfig, pick_peaks


def make_signal(x, y, detector_type: str = "Electron Multiplier") -> SignalData:
    return SignalData(
        metadata=SignalMetadata(x_unit="s", y_unit="a.u.", detector_type=detector_type),
        x_values=np.asarray(x, dtype=float),
        y_values=np.asarray(y, dtype=float),
    )


def gaussian(x: np.ndarray, center: float, height: float, sigma: float) -> np.ndarray:
    return height * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def test_gaussian_peaks_apex_height_area():
    x = np.linspace(0.0, 100.0, 1001)  # dx = 0.1
    y = gaussian(x, 30.0, 1000.0, 2.0) + gaussian(x, 70.0, 400.0, 3.0)
    cfg = PeakPickingConfig(
        sg_window_length=9,
        sg_polyorder=3,
        min_prominence=50.0,
        min_distance_x=5.0,
    )
    table = pick_peaks(make_signal(x, y), cfg, signal_name="TIC")

    assert isinstance(table, PeakTable)
    assert len(table.peaks) == 2
    p1, p2 = table.peaks
    assert [p.peak_id for p in table.peaks] == [0, 1]

    # 峰顶位置
    assert p1.apex == pytest.approx(30.0, abs=0.15)
    assert p2.apex == pytest.approx(70.0, abs=0.15)

    # 峰高（SG 平滑会让峰顶略降，给 5% 容差）
    assert p1.height == pytest.approx(1000.0, rel=0.05)
    assert p2.height == pytest.approx(400.0, rel=0.05)

    # 面积 ≈ 高斯解析面积 height * sigma * sqrt(2π)
    area1 = 1000.0 * 2.0 * math.sqrt(2 * math.pi)
    area2 = 400.0 * 3.0 * math.sqrt(2 * math.pi)
    assert p1.area == pytest.approx(area1, rel=0.03)
    assert p2.area == pytest.approx(area2, rel=0.03)

    # 积分区间：start < apex < end，且两峰区间不重叠
    for p in table.peaks:
        assert p.start < p.apex < p.end
    assert p1.end <= p2.start


def test_triangle_area_computed_exactly_by_trapezoid():
    # 在 y=0 基线上放一个分段线性三角形峰：从 x=4（y=0）线性升到 x=9（y=50）再降到 x=14（y=0）
    # 数学模型面积 = 底 10 × 高 50 / 2 = 250；用 raw 信号梯形积分应严格等于 250
    x = np.arange(21, dtype=float)
    y = np.zeros(21)
    y[5:14] = [10, 20, 30, 40, 50, 40, 30, 20, 10]
    cfg = PeakPickingConfig(sg_window_length=3, sg_polyorder=1, integration_signal="raw")
    table = pick_peaks(make_signal(x, y), cfg)

    assert len(table.peaks) == 1
    p = table.peaks[0]
    assert p.apex == 9.0
    assert p.height == pytest.approx(50.0)
    assert p.area == pytest.approx(250.0)
    assert p.start <= 5.0 and p.end >= 13.0  # 基线点位于峰两侧的谷底（y=0 平坦区）


def test_linear_baseline_is_subtracted():
    # 斜线上叠加一个三角形峰：基线从左端点线性升到右端点，面积 = 三角形自身面积
    x = np.arange(21, dtype=float)
    y = 10.0 + 1.0 * x  # 斜直线基线
    y[5:14] += [10, 20, 30, 40, 50, 40, 30, 20, 10]
    cfg = PeakPickingConfig(
        sg_window_length=3,
        sg_polyorder=1,
        integration_signal="raw",
        clip_below_baseline=False,
    )
    table = pick_peaks(make_signal(x, y), cfg)

    assert len(table.peaks) == 1
    p = table.peaks[0]
    assert p.apex == 9.0
    assert p.height == pytest.approx(50.0)
    assert p.area == pytest.approx(250.0)


def test_min_height_filters_small_peak():
    x = np.linspace(0.0, 100.0, 1001)
    y = gaussian(x, 30.0, 1000.0, 2.0) + gaussian(x, 70.0, 120.0, 2.0)
    cfg = PeakPickingConfig(sg_window_length=9, sg_polyorder=3, min_height=500.0)
    table = pick_peaks(make_signal(x, y), cfg)

    assert len(table.peaks) == 1
    assert table.peaks[0].apex == pytest.approx(30.0, abs=0.15)
    assert table.peaks[0].height == pytest.approx(1000.0, rel=0.05)


def test_min_prominence_filters_small_peak():
    x = np.linspace(0.0, 100.0, 1001)
    y = gaussian(x, 30.0, 1000.0, 2.0) + gaussian(x, 60.0, 150.0, 2.0)
    cfg = PeakPickingConfig(sg_window_length=9, sg_polyorder=3, min_prominence=300.0)
    table = pick_peaks(make_signal(x, y), cfg)

    assert len(table.peaks) == 1
    assert table.peaks[0].apex == pytest.approx(30.0, abs=0.15)


def test_min_distance_keeps_only_taller_of_close_peaks():
    x = np.linspace(0.0, 100.0, 1001)  # dx = 0.1 s
    # 两个峰相隔 1.2 s（12 个采样点），要求最小间距 5 s → 只能保留较高的那一个
    # （sigma=1 s 时两峰部分重叠，合成峰顶偏在两者之间、更靠近较高的 31.2 s 峰）
    y = gaussian(x, 30.0, 1000.0, 1.0) + gaussian(x, 31.2, 1200.0, 1.0)
    cfg = PeakPickingConfig(sg_window_length=5, sg_polyorder=2, min_distance_x=5.0)
    table = pick_peaks(make_signal(x, y), cfg)

    assert len(table.peaks) == 1
    assert 30.0 <= table.peaks[0].apex <= 31.2
    assert table.peaks[0].height > 1200.0


def test_no_peaks_returns_empty_table():
    x = np.linspace(0.0, 10.0, 101)
    y = np.full_like(x, 5.0)  # 平直线，无峰
    table = pick_peaks(make_signal(x, y), PeakPickingConfig())
    assert table.peaks == []
    assert table.method == "savgol_find_peaks_v1"


def test_table_records_method_and_parameter_snapshot():
    x = np.linspace(0.0, 50.0, 501)
    rng = np.random.default_rng(0)
    y = gaussian(x, 25.0, 100.0, 2.0) + rng.normal(0.0, 0.5, x.size)
    cfg = PeakPickingConfig(sg_window_length=9, sg_polyorder=2, min_prominence=50.0, min_distance_x=1.0)
    table = pick_peaks(make_signal(x, y), cfg, signal_name="TIC")

    assert table.chromatogram == "TIC"
    assert table.method == "savgol_find_peaks_v1"
    assert table.parameters == cfg.model_dump()
    assert table.parameters["clip_below_baseline"] is True
    assert table.parameters["min_height"] is None
    assert len(table.peaks) == 1
    assert [p.peak_id for p in table.peaks] == list(range(len(table.peaks)))
    p = table.peaks[0]
    assert p.start <= p.apex <= p.end
    assert p.snr is None and p.mz is None and p.label is None


def test_short_signal_shrinks_smoothing_window():
    # 7 个点 < sg_window_length=11 → 自动收缩为 7，仍可正常工作
    y = [0.0, 0.0, 10.0, 50.0, 10.0, 0.0, 0.0]
    x = np.arange(7, dtype=float)
    cfg = PeakPickingConfig(sg_window_length=11, sg_polyorder=3)
    table = pick_peaks(make_signal(x, y), cfg)
    assert len(table.peaks) == 1
    assert table.peaks[0].apex == 3.0

    # 点数不足以容纳 polyorder 时报错
    with pytest.raises(ValueError):
        pick_peaks(make_signal([0.0, 1.0, 0.0], [0.0, 1.0, 0.0]), PeakPickingConfig(sg_window_length=5, sg_polyorder=3))


def test_config_validation():
    with pytest.raises(ValidationError):
        PeakPickingConfig(sg_window_length=10)  # 偶数窗口
    with pytest.raises(ValidationError):
        PeakPickingConfig(sg_window_length=5, sg_polyorder=5)  # polyorder 不小于窗口
    with pytest.raises(ValidationError):
        PeakPickingConfig(min_prominence=-1.0)
    with pytest.raises(ValidationError):
        PeakPickingConfig(min_distance_x=-0.5)
    with pytest.raises(ValidationError):
        PeakPickingConfig(integration_signal="other")  # 只允许 smoothed / raw

    cfg = PeakPickingConfig()  # 默认参数合法
    assert cfg.sg_window_length == 11 and cfg.sg_polyorder == 3
    assert cfg.min_height is None and cfg.min_prominence is None and cfg.min_distance_x is None
