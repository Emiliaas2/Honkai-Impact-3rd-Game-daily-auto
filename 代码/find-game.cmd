@echo off
call "%~dp0run.cmd" --find-game
set "FIND_STATUS=%errorlevel%"
pause
exit /b %FIND_STATUS%
