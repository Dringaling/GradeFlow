@echo off
chcp 65001 >nul
setlocal EnableExtensions

set "GRADEFLOW_ROOT=%~dp0"
if "%GRADEFLOW_ROOT:~-1%"=="\" set "GRADEFLOW_ROOT=%GRADEFLOW_ROOT:~0,-1%"

echo ========================================================
echo   GradeFlow - Khoi dong va cai dat tu dong (Windows)
echo ========================================================

REM 1. Kiem tra Python >= 3.12 bang if errorlevel
set "PY_CMD="
where py >nul 2>&1
if errorlevel 1 goto :check_python_exe
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
if errorlevel 1 goto :check_python_exe
set "PY_CMD=py -3"
goto :python_ok

:check_python_exe
where python >nul 2>&1
if errorlevel 1 goto :python_missing
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
if errorlevel 1 goto :python_missing
set "PY_CMD=python"
goto :python_ok

:python_missing
echo [Loi] Khong tim thay Python 3.12 tro len tren may tinh nay.
echo Hay cai dat Python 3.12+ tu https://www.python.org/downloads/
echo (nho tich chon "Add python.exe to PATH"), sau do mo lai gradeflow.bat.
echo.
pause
exit /b 1

:python_ok
echo [OK] Da tim thay Python: %PY_CMD%

REM 2. Kiem tra va tu dong cai dat uv neu chua co
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
where uv >nul 2>&1
if not errorlevel 1 goto :uv_ok
%PY_CMD% -m uv --version >nul 2>&1
if not errorlevel 1 goto :uv_ok

echo [Cai dat] Khong tim thay uv. Dang tu dong cai dat uv tu astral.sh...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
where uv >nul 2>&1
if not errorlevel 1 goto :uv_ok

echo [Cai dat] Thu cai dat uv bang pip...
%PY_CMD% -m pip install --user uv
if errorlevel 1 goto :uv_failed
goto :uv_ok

:uv_failed
echo [Loi] Khong the cai dat tu dong cong cu uv.
echo Vui long kiem tra ket noi mang hoac cai thu cong: pip install uv
echo.
pause
exit /b 1

:uv_ok
REM 3. Chay PowerShell script truc tiep trong cua so hien tai (khong tach cua so)
set "PS_SCRIPT=%GRADEFLOW_ROOT%\scripts\gradeflow.ps1"
if not exist "%PS_SCRIPT%" (
    echo [Loi] Khong tim thay file "%PS_SCRIPT%".
    echo.
    pause
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
if errorlevel 1 (
    echo.
    echo [Loi] Qua trinh chay PowerShell gap su co. Xem chi tiet trong gradeflow-win.log.
    pause
    exit /b 1
)
exit /b 0
