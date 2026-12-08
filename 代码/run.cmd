@echo off
setlocal
if defined HONKAI_PYTHON goto custom

py -3 -B -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto launcher

python -B -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto standard

for /d %%D in ("%ProgramFiles%\MI\HyperConnect\*") do (
    if exist "%%~fD\resources\python-win\python.exe" set "HONKAI_PYTHON=%%~fD\resources\python-win\python.exe"
)
if defined HONKAI_PYTHON goto custom

echo Python 3.10 or newer is required. Set HONKAI_PYTHON to the path of python.exe.
set "HONKAI_STATUS=1"
goto done

:launcher
py -3 -B -X utf8 "%~dp0main.py" %*
set "HONKAI_STATUS=%errorlevel%"
goto done

:standard
python -B -X utf8 "%~dp0main.py" %*
set "HONKAI_STATUS=%errorlevel%"
goto done

:custom
"%HONKAI_PYTHON%" -B -X utf8 "%~dp0main.py" %*
set "HONKAI_STATUS=%errorlevel%"

:done
if "%~1"=="" pause
exit /b %HONKAI_STATUS%
