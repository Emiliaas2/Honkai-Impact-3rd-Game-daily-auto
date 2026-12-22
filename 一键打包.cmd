@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo 未找到项目的 .venv 环境，请按「文档\使用说明.md」中的「构建安装包」准备环境。
    goto failed
)
".venv\Scripts\python.exe" -B -X utf8 "代码\安装包\one_click.py" %*
if errorlevel 1 goto failed
popd
exit /b 0

:failed
popd
echo 打包未完成，请查看上面的错误信息。
if "%~1"=="" pause
exit /b 1
