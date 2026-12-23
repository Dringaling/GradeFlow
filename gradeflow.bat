@echo off
chcp 65001 >nul
setlocal EnableExtensions

set "GRADEFLOW_ROOT=%~dp0"
if "%GRADEFLOW_ROOT:~-1%"=="\" set "GRADEFLOW_ROOT=%GRADEFLOW_ROOT:~0,-1%"

REM 1. Kiem tra Python >= 3.12
set "PY_CMD="
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
    if %ERRORLEVEL%==0 set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
        if %ERRORLEVEL%==0 set "PY_CMD=python"
    )
)

if "%PY_CMD%"=="" (
    echo [Loi] Khong tim thay Python 3.12 tro len tren may tinh nay.
    echo Hay cai dat Python 3.12+ tu https://www.python.org/downloads/ (tich chon "Add python.exe to PATH"), sau do mo lai gradeflow.bat.
    echo.
    pause
    exit /b 1
)

REM 2. Kiem tra va tu dong cai dat uv neu chua co
where uv >nul 2>&1
if not %ERRORLEVEL%==0 (
    echo [Cai dat] Khong tim thay 'uv'. Dang tu dong cai dat uv...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
    where uv >nul 2>&1
    if not %ERRORLEVEL%==0 (
        echo [Cai dat] Thu cai dat uv bang pip...
        %PY_CMD% -m pip install --user uv
    )
)

REM 3. Goi PowerShell script (uu tien Windows Terminal wt.exe de hien thi fzf/gum va tieng Viet dep nhat)
set "PS_SCRIPT=%GRADEFLOW_ROOT%\scripts\gradeflow.ps1"
where wt >nul 2>&1
if %ERRORLEVEL%==0 (
    wt.exe -d "%GRADEFLOW_ROOT%" powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%"
    exit /b %ERRORLEVEL%
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%"
set "EXIT_CODE=%ERRORLEVEL%"
if not %EXIT_CODE%==0 (
    echo.
    pause
)
exit /b %EXIT_CODE%
