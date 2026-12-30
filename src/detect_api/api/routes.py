"""第 5 阶段：FastAPI 路由。

- GET  /health          健康检查
- POST /api/v1/analyze  上传原始文件 -> 解析 -> 寻峰 -> 组装 -> 返回 AnalysisResult JSON
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from detect_api.api.service import analyze_file
from detect_api.assembly import AnalysisResult
from detect_api.core.exceptions import DetectApiError
from detect_api.processing import PeakPickingConfig

router = APIRouter()

# 上传大小上限（字节），可用环境变量 DETECT_API_MAX_UPLOAD_BYTES 覆盖，默认 100 MB
MAX_UPLOAD_BYTES = int(os.environ.get("DETECT_API_MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))
_CHUNK_SIZE = 1 << 20  # 1 MiB

# 中文网页界面（单页 HTML，内联 CSS/JS）
_STATIC_DIR = Path(__file__).resolve().parent / "static"
_INDEX_HTML = _STATIC_DIR / "index.html"


@router.get("/", include_in_schema=False)
def web_ui() -> FileResponse:
    """中文网页界面：上传 .CDF -> 查看峰表 / TIC 峰图 -> 导出 CSV / 下载 JSON。"""
    return FileResponse(_INDEX_HTML, media_type="text/html; charset=utf-8")


@router.get("/health", summary="健康检查")
def health() -> dict[str, str]:
    """存活探针。"""
    return {"status": "ok"}


@router.post(
    "/api/v1/analyze",
    response_model=AnalysisResult,
    summary="上传原始文件并完成 解析 -> 寻峰 -> 组装",
    description=(
        "接收 multipart/form-data 上传的 GC-MS 原始数据文件（当前支持 ANDI/AIA .cdf），依次执行："
        "原始数据读取 -> 构造 SignalData(TIC) -> Savitzky-Golay 平滑与寻峰积分 -> 结果组装，"
        "返回 AnalysisResult JSON（原始文件摘要、算法名称/版本/参数快照、峰列表、统计摘要）。"
        "查询参数 include_signal=false 时省略 signal 中的 x_values / y_values 数组（只留元数据），"
        "响应体从约 108 KB 降到约 4 KB。"
    ),
    responses={
        413: {"description": "上传文件超过大小上限"},
        415: {"description": "不支持的原始数据格式（error_code=unsupported_format）"},
        422: {"description": "文件损坏、config 参数非法，或数据无法满足分析约束"},
    },
)
def analyze(
    file: UploadFile = File(..., description="GC-MS 原始数据文件（如 20150914-SN06.CDF）"),
    config: str | None = Form(
        None,
        description=(
            "可选：寻峰参数，JSON 对象字符串，键为 PeakPickingConfig 字段。"
            '例：{"sg_window_length": 11, "sg_polyorder": 3, "min_height": 100000, '
            '"min_prominence": 200000, "min_distance_x": 0.3}；不传则使用默认参数'
        ),
    ),
    include_signal: bool = Query(
        True,
        description=(
            "是否返回完整信号数组（signal.x_values / signal.y_values）。"
            "false 时 signal 只保留 metadata（采样率/单位/检测器类型），适合只要峰表与摘要的调用方"
        ),
    ),
) -> AnalysisResult | JSONResponse:
    """上传 -> 解析 -> 寻峰 -> 组装，返回结构化分析结果。"""
    cfg = _parse_config(config)

    # 只取文件名部分，防止路径穿越（如 ../../evil.cdf）
    filename = Path(file.filename or "").name
    if not filename or filename in (".", ".."):
        raise HTTPException(status_code=422, detail="缺少有效的文件名")

    # 上传内容写入临时目录，请求结束自动清理（不在服务器留存原始文件）
    with tempfile.TemporaryDirectory(prefix="detect_api_") as tmp_dir:
        dest = Path(tmp_dir) / filename
        _save_upload(file, dest)
        try:
            result = analyze_file(dest, cfg)
        except DetectApiError:
            # SourceFileNotFoundError / UnsupportedFormatError / CorruptedFileError
            # 由 app.py 中注册的全局异常处理器统一映射为 HTTP 状态码
            raise
        except ValueError as exc:
            # 数据/参数层面的分析失败（如信号点数不足以做 SG 平滑）
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    if include_signal:
        return result
    # 精简响应：结构与完整响应一致，仅去掉 signal 的 x_values / y_values 两个大数组
    lite = result.model_dump(mode="json", exclude={"signal": {"x_values", "y_values"}})
    return JSONResponse(content=lite)


def _parse_config(config: str | None) -> PeakPickingConfig:
    """把表单里的 config（JSON 字符串）解析并校验为 PeakPickingConfig；不传返回默认配置。"""
    if config is None or not config.strip():
        return PeakPickingConfig()
    try:
        data = json.loads(config)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=f"config 不是合法 JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="config 必须是 JSON 对象（键为 PeakPickingConfig 字段名）")
    try:
        return PeakPickingConfig.model_validate(data)
    except ValidationError as exc:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        raise HTTPException(status_code=422, detail={"message": "config 参数校验失败", "errors": errors}) from exc


def _save_upload(upload: UploadFile, dest: Path) -> int:
    """分块保存上传文件到 dest，边写边检查大小上限；返回写入的字节数。"""
    total = 0
    try:
        with open(dest, "wb") as out:
            while True:
                chunk = upload.file.read(_CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"上传文件超过大小上限（{MAX_UPLOAD_BYTES} 字节）",
                    )
                out.write(chunk)
    finally:
        upload.file.close()
    if total == 0:
        raise HTTPException(status_code=422, detail="上传文件为空")
    return total
