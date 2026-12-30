"""第 5 阶段：FastAPI 应用工厂与全局异常处理。

启动方式：
    uvicorn detect_api.api.app:app --host 0.0.0.0 --port 8000
接口文档：
    http://127.0.0.1:8000/docs  （Swagger UI）
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from detect_api import __version__
from detect_api.api import routes
from detect_api.core.exceptions import (
    CorruptedFileError,
    DetectApiError,
    ReaderError,
    SourceFileNotFoundError,
    UnsupportedFormatError,
)

DESCRIPTION = (
    "GC-MS 检测数据解析 API：上传原始数据文件（ANDI/AIA .cdf）→ 解析为统一中间模型 → "
    "TIC 信号寻峰积分 → 组装为统一分析结果 JSON。"
)


def _error_handler(status_code: int, error_code: str) -> Callable[[Request, Exception], Coroutine[Any, Any, JSONResponse]]:
    """生成把领域异常映射为 HTTP 响应的处理器，响应体：{"detail": ..., "error_code": ...}。"""

    async def handler(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status_code, content={"detail": str(exc), "error_code": error_code})

    return handler


def create_app() -> FastAPI:
    """创建 FastAPI 应用（工厂函数，便于测试时多次创建互不干扰）。"""
    app = FastAPI(
        title="GC-MS 检测数据解析 API",
        description=DESCRIPTION,
        version=__version__,
    )
    app.include_router(routes.router)

    # 领域异常 -> HTTP 状态码统一映射
    app.add_exception_handler(SourceFileNotFoundError, _error_handler(404, "source_file_not_found"))
    app.add_exception_handler(UnsupportedFormatError, _error_handler(415, "unsupported_format"))
    app.add_exception_handler(CorruptedFileError, _error_handler(422, "corrupted_file"))
    app.add_exception_handler(ReaderError, _error_handler(500, "reader_error"))
    app.add_exception_handler(DetectApiError, _error_handler(500, "detect_api_error"))
    return app


app = create_app()
