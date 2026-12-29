"""读取器注册表与格式路由。"""

from __future__ import annotations

from pathlib import Path

from detect_api.core.exceptions import SourceFileNotFoundError, UnsupportedFormatError
from detect_api.models import DataFormat
from detect_api.readers.base import RawDataReader

_REGISTRY: dict[DataFormat, type[RawDataReader]] = {}


def register_reader(cls: type[RawDataReader]) -> type[RawDataReader]:
    """类装饰器：把读取器子类登记到格式路由表。

    用法::

        @register_reader
        class CdfAiaReader(RawDataReader):
            format = DataFormat.CDF_AIA
            ...
    """
    fmt = getattr(cls, "format", None)
    if not isinstance(fmt, DataFormat):
        raise TypeError(f"{cls.__name__} 必须声明类属性 format: DataFormat")
    existing = _REGISTRY.get(fmt)
    if existing is not None and existing is not cls:
        raise ValueError(f"格式 {fmt} 已注册给 {existing.__name__}，不能重复注册 {cls.__name__}")
    _REGISTRY[fmt] = cls
    return cls


def registered_readers() -> dict[DataFormat, type[RawDataReader]]:
    """返回当前已注册的 格式 -> 读取器类 映射副本。"""
    return dict(_REGISTRY)


def resolve_reader(path: str | Path) -> RawDataReader:
    """按文件内容选择读取器并返回其实例。

    - 文件不存在 -> SourceFileNotFoundError
    - 无任何读取器匹配 -> UnsupportedFormatError
    """
    p = Path(path)
    if not p.is_file():
        raise SourceFileNotFoundError(str(p))
    for cls in _REGISTRY.values():
        try:
            matched = cls.can_read(p)
        except Exception:  # can_read 约定不抛异常，这里再兜底一次
            matched = False
        if matched:
            return cls()
    raise UnsupportedFormatError(p.name)
