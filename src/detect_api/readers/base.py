"""原始数据读取器抽象基类（第 1 阶段接口定义，第 2 阶段给出具体实现）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import ClassVar

from detect_api.core.exceptions import SourceFileNotFoundError
from detect_api.models import DataFormat, ParsedSample, RunMetadata


class RawDataReader(ABC):
    """原始数据读取器抽象基类：一种仪器文件格式对应一个子类。

    子类实现约定
    ------------
    1. 声明类属性 ``format``（对应 DataFormat 成员），可声明 ``extensions``；
    2. 实现三个方法：``can_read`` / ``read_metadata`` / ``read``；
    3. 只读源文件，不得修改或删除源文件；
    4. 单位统一：时间一律秒（字段以 ``_s`` 结尾），m/z 为 Th，强度保留仪器原始单位；
    5. 出错时抛出 ``detect_api.core.exceptions`` 中的 ReaderError 子类：
       文件不存在 -> SourceFileNotFoundError
       内容损坏 / 不符合格式 -> CorruptedFileError
    6. 读完后返回的 ParsedSample 必须通过模型自带的全部一致性校验。

    实现后使用 ``@register_reader`` 注册（见 readers/registry.py），
    调用方即可通过 ``read_sample(path)`` 按格式自动路由。
    """

    format: ClassVar[DataFormat]
    extensions: ClassVar[tuple[str, ...]] = ()

    @classmethod
    @abstractmethod
    def can_read(cls, path: Path) -> bool:
        """能否处理该文件。

        判断依据：扩展名 + 文件头魔数（例如 AIA CDF 以 b"CDF\\x01" 或 b"CDF\\x02" 开头）。
        本方法不得抛出异常：文件不存在或不可读时返回 False。
        """

    @abstractmethod
    def read_metadata(self, path: Path) -> RunMetadata:
        """只解析文件头 / 全局属性，返回 RunMetadata（快速，不加载谱图数组）。

        用于：上传后的快速预览、API 列表页、以及 read() 内部的元数据部分。
        """

    @abstractmethod
    def read(self, path: Path) -> ParsedSample:
        """完整解析：读取全部扫描与数据点，返回统一中间模型 ParsedSample。

        返回的 ParsedSample.peaks 必须为 None（寻峰积分属于第 3 阶段），
        chromatograms 至少包含一条 TIC。
        """

    # ---------- 供子类复用的工具 ----------

    @staticmethod
    def _require_file(path: str | Path) -> Path:
        """校验源文件存在且为普通文件，否则抛出 SourceFileNotFoundError。"""
        p = Path(path)
        if not p.is_file():
            raise SourceFileNotFoundError(str(p))
        return p
