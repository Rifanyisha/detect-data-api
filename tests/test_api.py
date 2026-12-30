"""第 5 阶段：FastAPI 接口测试（上传 -> 解析 -> 寻峰 -> 组装 -> 返回 JSON）。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from detect_api.api import create_app
from detect_api.processing import METHOD_NAME, METHOD_VERSION

# 复用第 2 阶段测试里的迷你 AIA 夹具（tests/ 目录在 pytest 的导入路径中）
from test_cdf_aia_reader import write_aia_fixture

client = TestClient(create_app())

# 迷你夹具用：只有 3 个点，窗口 3 + 2 阶多项式（三点精确拟合，不改变峰形），用原始信号积分
MINI_CONFIG = json.dumps({"sg_window_length": 3, "sg_polyorder": 2, "integration_signal": "raw", "min_height": 50.0})

RAW_SN06 = Path(__file__).resolve().parents[1] / "raw datas" / "MTBLS866" / "20150914-SN06.CDF"


def _post_mini(path: Path, config: str | None = MINI_CONFIG, filename: str | None = None):
    form = {"config": config} if config is not None else {}
    name = filename or path.name
    return client.post(
        "/api/v1/analyze",
        files={"file": (name, path.read_bytes(), "application/octet-stream")},
        data=form,
    )


# ---------------------------------------------------------------------------
# 基本信息
# ---------------------------------------------------------------------------

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_openapi_docs_available():
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    assert "/api/v1/analyze" in schema["paths"]
    assert "/health" in schema["paths"]
    assert "AnalysisResult" in schema["components"]["schemas"]


def test_root_serves_chinese_web_ui():
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    text = resp.text
    for marker in (
        "GC-MS 检测数据解析",
        "开始分析",
        "导出峰表 CSV",
        "下载峰图 PNG",
        "下载完整 JSON",
        "/api/v1/analyze?include_signal=true",
    ):
        assert marker in text


# ---------------------------------------------------------------------------
# 正常流程：迷你夹具（不依赖外部数据）
# ---------------------------------------------------------------------------

def test_analyze_mini_cdf_end_to_end(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    resp = _post_mini(path)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # 结果模型与原始文件摘要（可追溯）
    assert body["schema_version"] == "1.0.0"
    assert body["signal_name"] == "TIC"
    assert body["source"]["file_name"] == "mini.CDF"
    assert body["source"]["file_format"] == "cdf_aia"
    assert body["source"]["file_size_bytes"] == path.stat().st_size
    assert body["source"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert body["source"]["acquired_at"].startswith("2015-09-15T02:59:00")
    assert body["source"]["method_name"] == "TEST_METHOD_50_600"
    assert body["source"]["sample_name"] is None

    # 算法名称 / 版本号 / 参数快照
    assert body["algorithm"]["name"] == METHOD_NAME
    assert body["algorithm"]["version"] == METHOD_VERSION
    assert body["algorithm"]["parameters"]["sg_window_length"] == 3
    assert body["algorithm"]["parameters"]["integration_signal"] == "raw"
    assert body["algorithm"]["parameters"]["min_height"] == 50.0
    assert body["algorithm"]["parameters"]["min_prominence"] is None

    # SignalData（TIC 转来的信号 + 元数据）
    sig = body["signal"]
    assert sig["metadata"]["sampling_rate_hz"] == pytest.approx(2.0)  # dx=0.5 s -> 2 Hz
    assert sig["metadata"]["x_unit"] == "s"
    assert sig["metadata"]["y_unit"] == "a.u."
    assert sig["metadata"]["detector_type"] == "Electron Multiplier"
    assert sig["x_values"] == [10.0, 10.5, 11.0]
    assert sig["y_values"] == [700.0, 1200.0, 900.0]

    # 峰与统计摘要：x=10.5 处唯一峰；基线 (10,700)-(11,900)，峰高 1200-800=400，面积 = 2 个三角形 = 200
    assert len(body["peaks"]) == 1
    peak = body["peaks"][0]
    assert peak["peak_id"] == 0
    assert peak["apex"] == 10.5
    assert peak["height"] == pytest.approx(400.0)
    assert peak["area"] == pytest.approx(200.0)
    assert body["summary"] == {
        "peak_count": 1,
        "total_area": pytest.approx(200.0),
        "max_height": pytest.approx(400.0),
    }


def test_uploaded_filename_is_sanitized(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    # 文件名带路径穿越，应只保留最后一段
    resp = _post_mini(path, filename="../../evil.CDF")
    assert resp.status_code == 200, resp.text
    assert resp.json()["source"]["file_name"] == "evil.CDF"


def test_include_signal_false_returns_lite_response(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    full = _post_mini(path)  # 默认 include_signal=true，含完整数组
    assert full.status_code == 200

    lite = client.post(
        "/api/v1/analyze?include_signal=false",
        files={"file": ("mini.CDF", path.read_bytes(), "application/octet-stream")},
        data={"config": MINI_CONFIG},
    )
    assert lite.status_code == 200, lite.text
    body = lite.json()

    # 顶层结构一致，只有 signal 中不再带 x_values / y_values 两个大数组
    assert list(body) == list(full.json())
    assert body["signal"] == {"metadata": full.json()["signal"]["metadata"]}
    assert "x_values" not in body["signal"] and "y_values" not in body["signal"]
    # 峰表、摘要、算法信息与完整响应完全相同
    assert body["peaks"] == full.json()["peaks"]
    assert body["summary"] == full.json()["summary"]
    assert body["algorithm"] == full.json()["algorithm"]
    assert body["source"] == full.json()["source"]
    # 响应体变小（迷你夹具只有 3 个点，差距不大；真实数据的对比见下方 SN06 用例）
    assert len(lite.content) < len(full.content)


@pytest.mark.skipif(not RAW_SN06.is_file(), reason=f"真实数据不存在: {RAW_SN06}")
def test_include_signal_false_real_sn06_shrinks_response():
    content = RAW_SN06.read_bytes()
    cfg = json.dumps({"min_height": 1e5, "min_prominence": 2e5, "min_distance_x": 0.3})
    files = {"file": ("20150914-SN06.CDF", content, "application/octet-stream")}

    full = client.post("/api/v1/analyze", files=files, data={"config": cfg})
    lite = client.post("/api/v1/analyze?include_signal=false", files=files, data={"config": cfg})
    assert full.status_code == 200, full.text[:300]
    assert lite.status_code == 200, lite.text[:300]

    fb, lb = full.json(), lite.json()
    assert len(fb["signal"]["x_values"]) == len(fb["signal"]["y_values"]) == 5208
    assert set(lb["signal"]) == {"metadata"}
    assert lb["signal"]["metadata"] == fb["signal"]["metadata"]
    assert lb["peaks"] == fb["peaks"]
    assert lb["summary"] == fb["summary"]
    # 完整响应约 108 KB（主要被 5208 点数组占据），精简响应不到 10 KB
    assert len(full.content) > 100_000
    assert len(lite.content) < 10_000


# ---------------------------------------------------------------------------
# 真实数据：SN06 全链路（文件不存在时跳过）
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not RAW_SN06.is_file(), reason=f"真实数据不存在: {RAW_SN06}")
def test_analyze_real_sn06():
    content = RAW_SN06.read_bytes()
    cfg = json.dumps({"min_height": 1e5, "min_prominence": 2e5, "min_distance_x": 0.3})
    resp = client.post(
        "/api/v1/analyze",
        files={"file": ("20150914-SN06.CDF", content, "application/octet-stream")},
        data={"config": cfg},
    )
    assert resp.status_code == 200, resp.text[:500]
    body = resp.json()

    assert body["source"]["file_name"] == "20150914-SN06.CDF"
    assert body["source"]["file_format"] == "cdf_aia"
    assert body["source"]["file_size_bytes"] == 9_445_456
    assert body["source"]["sha256"] == hashlib.sha256(content).hexdigest()
    assert body["source"]["acquired_at"].startswith("2015-09-14T15:16:00")
    assert body["source"]["method_name"] == "MS50_600_Gradient7"

    # TIC 信号来自 5208 个扫描
    assert len(body["signal"]["x_values"]) == 5208
    assert len(body["signal"]["y_values"]) == 5208
    assert body["signal"]["metadata"]["detector_type"] == "Electron Multiplier"
    assert 2.5 < body["signal"]["metadata"]["sampling_rate_hz"] < 2.8  # 约 2.667 Hz

    # 检出峰与摘要一致
    n = len(body["peaks"])
    assert n > 0
    assert body["summary"]["peak_count"] == n
    assert body["summary"]["max_height"] == pytest.approx(max(p["height"] for p in body["peaks"]))
    assert body["summary"]["total_area"] == pytest.approx(sum(p["area"] for p in body["peaks"]))
    assert [p["peak_id"] for p in body["peaks"]] == list(range(n))
    apexes = [p["apex"] for p in body["peaks"]]
    assert apexes == sorted(apexes)
    for p in body["peaks"]:
        assert p["start"] <= p["apex"] <= p["end"]
    assert body["algorithm"]["parameters"]["min_height"] == 1e5
    assert body["algorithm"]["parameters"]["min_prominence"] == 2e5
    assert body["algorithm"]["parameters"]["min_distance_x"] == 0.3


@pytest.mark.skipif(not RAW_SN06.is_file(), reason=f"真实数据不存在: {RAW_SN06}")
def test_analyze_real_sn06_with_default_config():
    resp = client.post(
        "/api/v1/analyze",
        files={"file": ("20150914-SN06.CDF", RAW_SN06.read_bytes(), "application/octet-stream")},
    )
    assert resp.status_code == 200, resp.text[:500]
    body = resp.json()
    assert body["algorithm"]["parameters"]["sg_window_length"] == 11
    assert body["algorithm"]["parameters"]["sg_polyorder"] == 3
    assert body["summary"]["peak_count"] == len(body["peaks"]) > 0


# ---------------------------------------------------------------------------
# 错误分支
# ---------------------------------------------------------------------------

def test_missing_file_field_is_422():
    resp = client.post("/api/v1/analyze", data={"config": "{}"})
    assert resp.status_code == 422


def test_unsupported_format_returns_415(tmp_path):
    resp = client.post(
        "/api/v1/analyze",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert resp.status_code == 415
    body = resp.json()
    assert body["error_code"] == "unsupported_format"
    assert "notes.txt" in body["detail"]


def test_corrupted_cdf_returns_422(tmp_path):
    resp = client.post(
        "/api/v1/analyze",
        files={"file": ("broken.CDF", b"CDF\x01" + b"\x00" * 64, "application/octet-stream")},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error_code"] == "corrupted_file"


def test_empty_upload_returns_422():
    resp = client.post(
        "/api/v1/analyze",
        files={"file": ("empty.CDF", b"", "application/octet-stream")},
    )
    assert resp.status_code == 422
    assert "空" in resp.json()["detail"]


def test_invalid_config_json_returns_422(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    resp = _post_mini(path, config="{not json")
    assert resp.status_code == 422
    assert "JSON" in resp.json()["detail"]


def test_config_must_be_json_object(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    resp = _post_mini(path, config="[1, 2, 3]")
    assert resp.status_code == 422
    assert "JSON 对象" in resp.json()["detail"]


def test_invalid_config_values_return_422_with_errors(tmp_path):
    path = write_aia_fixture(tmp_path / "mini.CDF")
    resp = _post_mini(path, config=json.dumps({"min_prominence": -1.0}))  # 显著度不能为负（字段级约束）
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["message"] == "config 参数校验失败"
    assert detail["errors"][0]["loc"] == ["min_prominence"]

    # 模型级约束（偶数窗口）同样返回 422
    resp = _post_mini(path, config=json.dumps({"sg_window_length": 10}))
    assert resp.status_code == 422
    assert "奇数" in resp.json()["detail"]["errors"][0]["msg"]


def test_analysis_value_error_returns_422(tmp_path):
    # 3 个点的迷你信号无法用 5 阶多项式、5 点窗口做 SG 平滑 -> ValueError -> 422
    path = write_aia_fixture(tmp_path / "mini.CDF")
    resp = _post_mini(path, config=json.dumps({"sg_window_length": 5, "sg_polyorder": 5}))
    assert resp.status_code == 422


def test_oversized_upload_returns_413(tmp_path, monkeypatch):
    from detect_api.api import routes

    monkeypatch.setattr(routes, "MAX_UPLOAD_BYTES", 16)
    path = write_aia_fixture(tmp_path / "mini.CDF")
    resp = _post_mini(path)
    assert resp.status_code == 413
    assert "上限" in resp.json()["detail"]
