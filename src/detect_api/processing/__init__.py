"""第 3 阶段：信号处理与寻峰积分。

- config.PeakPickingConfig：寻峰 / 积分参数配置
- peak_picking.pick_peaks：SignalData -> PeakTable
  （Savitzky-Golay 平滑 -> find_peaks 寻峰 -> 确定左右基线点 -> 梯形法则积分）
"""

from detect_api.processing.config import PeakPickingConfig
from detect_api.processing.peak_picking import METHOD_NAME, METHOD_VERSION, pick_peaks

__all__ = ["METHOD_NAME", "METHOD_VERSION", "PeakPickingConfig", "pick_peaks"]
