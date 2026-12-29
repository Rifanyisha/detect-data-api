"""项目异常层次。

第 5 阶段 API 层根据异常类型映射 HTTP 状态码，例如：
- SourceFileNotFoundError      -> 404
- UnsupportedFormatError       -> 415
- CorruptedFileError           -> 422
"""

from __future__ import annotations


class DetectApiError(Exception):
    """项目异常基类。"""


class ReaderError(DetectApiError):
    """原始数据读取相关错误的基类。"""


class SourceFileNotFoundError(ReaderError):
    """源文件不存在或不是普通文件。"""

    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(f"源文件不存在或不是文件: {path}")


class UnsupportedFormatError(ReaderError):
    """没有任何已注册的读取器能处理该文件。"""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"不支持的原始数据格式（无匹配的读取器）: {name}")


class CorruptedFileError(ReaderError):
    """文件损坏，或内容不符合其格式规范。"""

    def __init__(self, message: str) -> None:
        super().__init__(f"文件损坏或不符合格式规范: {message}")
