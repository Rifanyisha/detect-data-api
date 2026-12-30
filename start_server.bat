@echo off
chcp 65001 >nul
title GC-MS 检测数据解析 API
cd /d "%~dp0"

echo ============================================================
echo   GC-MS 检测数据解析 API 正在启动...
echo   启动成功后请保持本窗口不要关闭（关闭窗口 = 停止服务）
echo.
echo   本机访问：      http://127.0.0.1:8000/
echo   局域网访问：    http://本机IP:8000/  （例如 http://192.168.43.224:8000/）
echo ============================================================
echo.

python -m uvicorn detect_api.api.app:app --host 0.0.0.0 --port 8000

echo.
echo 服务已停止。如果上方出现报错，请截图反馈。
pause
