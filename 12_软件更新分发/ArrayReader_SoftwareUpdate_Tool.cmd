@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -B "%~dp0tools\software_release.py" %*
set "RC=%ERRORLEVEL%"
if "%RC%" NEQ "0" pause
popd
exit /b %RC%
