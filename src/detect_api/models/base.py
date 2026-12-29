"""所有中间模型共用的 Pydantic 基类。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class DetectModel(BaseModel):
    """项目内所有 Pydantic 模型的基类。

    - arbitrary_types_allowed：允许 FloatArray / IntArray 这类 numpy 数组字段
    - extra="forbid"：统一中间模型是严格契约，出现未定义字段直接报错
    """

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")
