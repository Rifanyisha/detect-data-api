"""统一中间模型的公共常量与枚举。"""

from __future__ import annotations

from enum import StrEnum

# 中间模型版本号：字段发生破坏性变更时提升
SCHEMA_VERSION = "0.1.0"


class Polarity(StrEnum):
    """电离极性，值即常规符号表示。"""

    POSITIVE = "+"
    NEGATIVE = "-"
    UNKNOWN = "unknown"


class ChromatogramKind(StrEnum):
    """色谱图类型。"""

    TIC = "TIC"      # 总离子流色谱图
    EIC = "EIC"      # 提取离子色谱图
    OTHER = "OTHER"


class DataFormat(StrEnum):
    """原始数据格式标识。

    新增一种仪器格式时：在这里加成员 -> 新建 Reader 子类 -> 注册。
    """

    CDF_AIA = "cdf_aia"  # ANDI/AIA NetCDF (.cdf)，当前 MTBLS866 数据即此格式
