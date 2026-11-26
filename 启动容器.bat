@echo off
chcp 65001 >nul
title DataInsight A2A Demo - Docker 容器一键启动
setlocal
cd /d "D:\A_Project\A2A"

echo ============================================
echo   DataInsight A2A Demo - Docker 容器一键启动
echo   平台 MySQL:13306  Redis:16379  演示库:23306
echo ============================================
echo.

echo [1/3] 检查 Docker 引擎...
docker info >nul 2>&1
if not errorlevel 1 goto engineready

echo       Docker 未运行，正在启动 Docker Desktop（首次约 30-60 秒）...
start "" "C:\Program Files\Docker\Docker\Docker Desktop.exe"

set /a tries=0
set /a wsl_done=0
:waitloop
timeout /t 5 /nobreak >nul
docker info >nul 2>&1
if not errorlevel 1 goto engineready
set /a tries+=1
if %tries% GEQ 60 goto enginefail
if %tries% EQU 12 if %wsl_done% EQU 0 (
    set /a wsl_done=1
    echo       引擎迟迟未就绪，自动执行修复：关闭 Docker Desktop + wsl --shutdown 重置 WSL...
    taskkill /F /IM "Docker Desktop.exe" >nul 2>&1
    wsl --shutdown
    timeout /t 8 /nobreak >nul
    start "" "C://Program Files//Docker//Docker//Docker Desktop.exe"
    echo       已重启 Docker Desktop，继续等待...
)
echo       等待 Docker 引擎就绪...（第 %tries% 次，最长 5 分钟）
goto waitloop

:enginefail
echo [失败] 5 分钟内 Docker 引擎未就绪。请手动打开 Docker Desktop，确认左下角
echo        显示 Engine running 后，重新双击本文件。
pause
exit /b 1

:engineready
echo       Docker 引擎已就绪。

echo [2/3] 启动平台容器（datainsight-mysql:13306 / datainsight-redis:16379）...
docker compose up -d
if errorlevel 1 (
    echo [失败] docker compose up 失败，请查看上方输出。
    pause
    exit /b 1
)

echo      启动演示数据库容器（datainsight-demo-1af40aa5:23306）...
docker start datainsight-demo-1af40aa5 >nul 2>&1
if errorlevel 1 (
    echo       [提示] 演示库容器启动失败或不存在，6 个 Agent 进程首次启动时
    echo              会自动重建它：双击 启动演示.bat 即可。
)

echo [3/3] 容器状态：
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" | findstr /i "datainsight"
echo.
echo ============================================
echo   完成！A2A 平台容器已启动。
echo   平台 MySQL : 127.0.0.1:13306
echo   平台 Redis : 127.0.0.1:16379
echo   演示库     : 127.0.0.1:23306
echo   完整演示（6 个进程 + 前端 5175）请双击 启动演示.bat
echo ============================================
pause
