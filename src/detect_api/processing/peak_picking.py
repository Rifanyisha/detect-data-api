"""第 3 阶段：基于 scipy.signal 的寻峰与积分。

对一条 SignalData 的处理流程：

    1. Savitzky-Golay 平滑：压低噪声、保留峰高与峰形；
    2. scipy.signal.find_peaks 在平滑曲线上寻峰，
       过滤条件为 峰高阈值(min_height) / 峰间距(min_distance_x) / 显著度(min_prominence)；
    3. 对每个峰确定左右基线点：
       每个峰的候选范围 = [与前一个峰顶的中点, 与后一个峰顶的中点]，首尾峰延伸到信号端点；
       在该范围内取平滑曲线的最低点（谷底）作为左 / 右基线点，
       多邻峰时由中点限制保证相邻峰的积分区间互不重叠；
    4. 左右基线点连成直线基线，在 [左基线点, 右基线点] 上对 (信号 - 基线)
       用梯形法则求积分得到峰面积；峰顶处基线校正后的高度即峰高；
    5. 组装为 PeakTable（Peak 的 start / end / apex 与 SignalData 的 x 轴同单位）。
"""

from __future__ import annotations

import numpy as np
from scipy.signal import find_peaks, peak_prominences, savgol_filter

from detect_api.models import Peak, PeakTable, SignalData
from detect_api.processing.config import PeakPickingConfig

# 写入 PeakTable.method 的方法标识与算法版本号（写入 AnalysisResult.algorithm）
METHOD_NAME = "savgol_find_peaks_v1"
METHOD_VERSION = "1.0.0"


def _effective_sg_window(n_points: int, cfg: PeakPickingConfig) -> int:
    """确定实际使用的 Savitzky-Golay 窗口长度。

    正常情况使用 cfg.sg_window_length；若信号点数不足（n_points < 窗口长度），
    自动收缩为不超过 n_points 的最大奇数；收缩后仍不满足 polyorder 要求则报错。
    """
    window = cfg.sg_window_length
    if n_points < window:
        window = n_points if n_points % 2 == 1 else n_points - 1
    if window < 3 or window <= cfg.sg_polyorder:
        raise ValueError(
            f"信号点数({n_points})不足，无法进行 Savitzky-Golay 平滑"
            f"（窗口={window}, polyorder={cfg.sg_polyorder}）"
        )
    return window


def _min_distance_in_points(x: np.ndarray, min_distance_x: float | None) -> int | None:
    """把 x 轴单位的峰间距换算为采样点间距（find_peaks 的 distance 以点数为单位）。"""
    if min_distance_x is None or min_distance_x <= 0 or x.size < 2:
        return None
    dx = float(np.median(np.diff(x)))  # 用中位步长，对局部采样不均匀更稳健
    if dx <= 0:
        raise ValueError("x_values 必须递增，无法把 min_distance_x 换算为点数")
    return max(1, int(round(min_distance_x / dx)))


def _find_baseline_points(y_smooth: np.ndarray, apex: int, left_limit: int, right_limit: int) -> tuple[int, int]:
    """在限定范围内确定左、右基线点下标（谷底）。

    - 左基线点：在 [left_limit, apex] 内取平滑曲线最低点；
    - 右基线点：在 [apex, right_limit] 内取平滑曲线最低点；
    - 若区间内有多点同为最小值（平坦基线），取离峰顶最近的那个点，
      避免基线点被拉到很远的平坦区域边缘。
    """
    left_seg = y_smooth[left_limit : apex + 1]
    right_seg = y_smooth[apex : right_limit + 1]

    # flatnonzero 返回所有等于最小值的相对下标；左侧取最后一个（最靠右、离峰顶最近），
    # 右侧取第一个（最靠左、离峰顶最近）
    left_rel = int(np.flatnonzero(left_seg == left_seg.min())[-1])
    right_rel = int(np.flatnonzero(right_seg == right_seg.min())[0])
    return left_limit + left_rel, apex + right_rel


def _linear_baseline(xs: np.ndarray, xl: float, yl: float, xr: float, yr: float) -> np.ndarray:
    """连接左右基线点 (xl, yl) 与 (xr, yr) 的直线在 xs 各点上的取值。"""
    if xr > xl:
        return yl + (yr - yl) * (xs - xl) / (xr - xl)
    # 退化情况：左右基线点重合（单点区间），用水平基线
    return np.full(xs.shape, yl, dtype=np.float64)


def pick_peaks(
    signal: SignalData,
    config: PeakPickingConfig | None = None,
    *,
    signal_name: str = "signal",
) -> PeakTable:
    """对一条 SignalData 执行 平滑 -> 寻峰 -> 基线 -> 梯形积分，返回 PeakTable。

    参数
    ----
    signal : SignalData
        输入信号；x_values / y_values 为等长一维数组（SignalData 已保证）。
    config : PeakPickingConfig | None
        寻峰与积分参数；None 时使用默认参数。
    signal_name : str
        写入 PeakTable.chromatogram 的信号名称（如 "TIC"）。

    返回
    ----
    PeakTable
        peaks 按 apex 升序编号；method 记录方法标识，parameters 记录参数快照，便于复现。

    异常
    ----
    ValueError
        平滑窗口与信号点数/多项式阶数不匹配，或 x 轴非递增导致无法换算峰间距。
    """
    cfg = config or PeakPickingConfig()
    x = signal.x_values
    y = signal.y_values
    n = int(y.size)

    # ---- 1. Savitzky-Golay 平滑 -------------------------------------------------
    # 用局部多项式拟合滑动窗口，既平滑噪声又比移动平均更好地保留峰顶高度和宽度
    window = _effective_sg_window(n, cfg)
    y_smooth = savgol_filter(y, window_length=window, polyorder=cfg.sg_polyorder, mode="interp")

    # ---- 2. 寻峰 ---------------------------------------------------------------
    # find_peaks 返回严格局部极大值的下标；三个过滤条件传 None 即不启用：
    #   height      : 峰顶绝对高度下限（y 单位）
    #   prominence  : 峰顶相对两侧谷底的最小高差（y 单位）
    #   distance    : 相邻峰顶最小间隔（点数，这里由 min_distance_x 换算）
    peak_idx, _ = find_peaks(
        y_smooth,
        height=cfg.min_height,
        prominence=cfg.min_prominence,
        distance=_min_distance_in_points(x, cfg.min_distance_x),
    )
    peak_idx = np.asarray(peak_idx, dtype=np.int64)

    # 2b. 数值保护：剔除平滑/浮点运算产生的伪峰
    #     - 近似常数的信号（动态范围淹没在浮点误差内）直接视为无峰，避免把 1e-14 级抖动当峰；
    #     - 丢弃显著度 <= 动态范围 × 1e-12 的伪峰（如高斯尾部下溢处的数值毛刺）。
    magnitude = float(np.max(np.abs(y_smooth)))
    dynamic_range = float(np.max(y_smooth) - np.min(y_smooth))
    if dynamic_range <= 1e-12 * max(magnitude, 1e-12):
        peak_idx = peak_idx[:0]
    elif peak_idx.size:
        prominences = peak_prominences(y_smooth, peak_idx)[0]
        peak_idx = peak_idx[prominences > 1e-12 * dynamic_range]

    # 定量所用的信号：默认用平滑后曲线，也可切换到原始信号
    y_int = y_smooth if cfg.integration_signal == "smoothed" else y

    # ---- 3/4. 逐峰：确定基线点 -> 直线基线 -> 梯形积分 ----------------------------
    peaks: list[Peak] = []
    m = int(peak_idx.size)
    for k, i in enumerate(peak_idx):
        i = int(i)

        # 3a. 候选积分范围的左右上限：与相邻峰顶的中点（首/尾峰延伸到信号端点）。
        #     用“中点”而非相邻峰顶，保证相邻峰的积分区间不会重叠。
        left_limit = 0 if k == 0 else int((peak_idx[k - 1] + i) // 2)
        right_limit = n - 1 if k == m - 1 else int((i + peak_idx[k + 1]) // 2)

        # 3b. 左右基线点 = 各自半区间内平滑曲线的最低点（谷底）
        left, right = _find_baseline_points(y_smooth, i, left_limit, right_limit)

        # 4a. 取 [left, right] 区间数据，构造直线基线并做基线校正
        xs = x[left : right + 1]
        ys = y_int[left : right + 1]
        baseline = _linear_baseline(xs, float(x[left]), float(y_int[left]), float(x[right]), float(y_int[right]))
        corrected = ys - baseline
        if cfg.clip_below_baseline:
            # 基线以下的噪声小凹陷不计入面积（否则可能拉低面积甚至出现负值）
            corrected = np.clip(corrected, 0.0, None)

        # 4b. 梯形法则求面积：∫(信号 - 基线) dx。
        #     对均匀 / 不均匀 x 都适用；面积单位 = y 单位 × x 单位
        area = float(np.trapezoid(corrected, xs))

        # 4c. 峰高 = 峰顶处基线校正后的高度；Peak 模型要求 >= 0，这里兜底截断
        height = float(max(0.0, corrected[i - left]))

        peaks.append(
            Peak(
                peak_id=k,
                start=float(x[left]),
                end=float(x[right]),
                apex=float(x[i]),
                height=height,
                area=area,
            )
        )

    # ---- 5. 结果组装：方法标识 + 参数快照 -----------------------------------------
    return PeakTable(
        chromatogram=signal_name,
        method=METHOD_NAME,
        parameters=cfg.model_dump(),
        peaks=peaks,
    )
