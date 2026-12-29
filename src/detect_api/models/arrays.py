"""numpy 数组字段类型。

一个 CDF 文件就有约 90 万个数据点，不能逐点建 Pydantic 对象，
因此大容量数值序列用列式 numpy 数组承载：
- 校验时：任意可转为一维数组的输入（list / tuple / ndarray）都会被转成 ndarray；
- 序列化为 JSON 时：输出为普通 list（供后续 API 层使用）。
"""

from __future__ import annotations

from typing import Annotated, Any

import numpy as np
from pydantic import BeforeValidator, PlainSerializer


def _as_float_array(value: Any) -> np.ndarray:
    arr = np.asarray(value, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"期望一维数组，实际 ndim={arr.ndim}")
    return arr


def _as_int_array(value: Any) -> np.ndarray:
    arr = np.asarray(value, dtype=np.int64)
    if arr.ndim != 1:
        raise ValueError(f"期望一维数组，实际 ndim={arr.ndim}")
    return arr


FloatArray = Annotated[
    np.ndarray,
    BeforeValidator(_as_float_array),
    PlainSerializer(lambda a: a.tolist(), return_type=list[float], when_used="json"),
]

IntArray = Annotated[
    np.ndarray,
    BeforeValidator(_as_int_array),
    PlainSerializer(lambda a: a.tolist(), return_type=list[int], when_used="json"),
]
