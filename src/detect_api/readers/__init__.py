"""原始数据读取层（第 1 阶段接口 + 第 2 阶段具体读取器）。

- base.RawDataReader：读取器抽象基类
- registry：格式注册与路由
- 第 2 阶段在本包添加 cdf_aia.py（CdfAiaReader）并在下方导入，以触发 @register_reader 注册
"""

from __future__ import annotations

from pathlib import Path

from detect_api.models import ParsedSample, RunMetadata
from detect_api.readers.base import RawDataReader
from detect_api.readers.registry import register_reader, registered_readers, resolve_reader

__all__ = [
    "RawDataReader",
    "read_sample",
    "read_sample_metadata",
    "register_reader",
    "registered_readers",
    "resolve_reader",
]

# 第 2 阶段在此导入具体读取器以完成注册，例如：
# from detect_api.readers import cdf_aia  # noqa: F401


def read_sample(path: str | Path) -> ParsedSample:
    """按格式路由到对应读取器，完整解析为 ParsedSample。"""
    return resolve_reader(path).read(Path(path))


def read_sample_metadata(path: str | Path) -> RunMetadata:
    """按格式路由到对应读取器，只解析元数据。"""
    return resolve_reader(path).read_metadata(Path(path))
