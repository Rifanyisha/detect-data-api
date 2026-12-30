"""第 5 阶段：FastAPI 封装。

- service.analyze_file：与 HTTP 无关的分析流水线（解析 -> SignalData -> 寻峰 -> 组装）
- routes：/health、/api/v1/analyze
- app.create_app / app：FastAPI 应用与全局异常处理

启动：uvicorn detect_api.api.app:app --host 0.0.0.0 --port 8000
文档：http://127.0.0.1:8000/docs
"""

from detect_api.api.app import app, create_app

__all__ = ["app", "create_app"]
