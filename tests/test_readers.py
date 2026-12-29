"""原始数据读取器接口（第 1 阶段）的测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from detect_api.core.exceptions import SourceFileNotFoundError, UnsupportedFormatError
from detect_api.models import DataFormat
from detect_api.readers import (
    RawDataReader,
    read_sample,
    read_sample_metadata,
    register_reader,
    registered_readers,
    resolve_reader,
)


def _make_reader(format: DataFormat = DataFormat.CDF_AIA, extensions: tuple[str, ...] = (".cdf",)):
    """构造一个用于测试的最小读取器实现。"""

    class DummyReader(RawDataReader):
        @classmethod
        def can_read(cls, path: Path) -> bool:
            try:
                with open(path, "rb") as fh:
                    return path.suffix.lower() in cls.extensions and fh.read(3) == b"CDF"
            except OSError:
                return False

        def read_metadata(self, path: Path):
            self._require_file(path)
            return "META"

        def read(self, path: Path):
            self._require_file(path)
            return "SAMPLE"

    DummyReader.format = format
    DummyReader.extensions = extensions
    DummyReader.__name__ = f"DummyReader_{format.value}"
    return DummyReader


@pytest.fixture
def empty_registry(monkeypatch):
    from detect_api.readers import registry

    monkeypatch.setattr(registry, "_REGISTRY", {})
    return registry._REGISTRY


def test_base_class_is_abstract():
    with pytest.raises(TypeError):
        RawDataReader()


def test_incomplete_subclass_cannot_be_instantiated():
    class Incomplete(RawDataReader):
        format = DataFormat.CDF_AIA

    with pytest.raises(TypeError):
        Incomplete()


def test_resolve_reader_without_match_raises(tmp_path, empty_registry):
    unknown = tmp_path / "anything.xyz"
    unknown.write_bytes(b"some bytes")
    with pytest.raises(UnsupportedFormatError):
        resolve_reader(unknown)


def test_register_and_dispatch(tmp_path, empty_registry):
    reader_cls = _make_reader()
    register_reader(reader_cls)
    assert registered_readers() == {DataFormat.CDF_AIA: reader_cls}

    cdf = tmp_path / "20150914-SN02.CDF"
    cdf.write_bytes(b"CDF\x01" + b"\x00" * 16)
    assert isinstance(resolve_reader(cdf), reader_cls)
    assert read_sample(cdf) == "SAMPLE"
    assert read_sample_metadata(cdf) == "META"


def test_duplicate_format_registration_raises(empty_registry):
    register_reader(_make_reader())
    with pytest.raises(ValueError):
        register_reader(_make_reader())


def test_register_requires_format(empty_registry):
    class NoFormat(RawDataReader):
        @classmethod
        def can_read(cls, path):
            return False

        def read_metadata(self, path):
            return None

        def read(self, path):
            return None

    with pytest.raises(TypeError):
        register_reader(NoFormat)


def test_missing_file_raises_source_file_not_found(tmp_path, empty_registry):
    register_reader(_make_reader())
    with pytest.raises(SourceFileNotFoundError):
        read_sample(tmp_path / "missing.CDF")


def test_can_read_never_raises_for_missing_file(tmp_path, empty_registry):
    reader_cls = _make_reader()
    assert reader_cls.can_read(tmp_path / "missing.CDF") is False
    # 文件存在但不是 CDF 魔数 -> 不匹配 -> 抛出 UnsupportedFormatError
    other = tmp_path / "fake.CDF"
    other.write_bytes(b"XXXX")
    register_reader(reader_cls)
    with pytest.raises(UnsupportedFormatError):
        resolve_reader(other)
