#Requires -Version 5.1
<#
.SYNOPSIS
    GradeFlow Windows launcher, installer, A-B updater, and Desktop shortcut creator.
    Saved as UTF-8 with BOM + CRLF for Windows PowerShell 5.1 compatibility.
#>

$ErrorActionPreference = "Stop"

# Ensure UTF-8 encoding for Vietnamese characters and fzf/gum rendering.
cmd /c "chcp 65001 >nul"
[Console]::InputEncoding  = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = "1"

$GradeFlowRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $GradeFlowRoot

$LogPath = Join-Path $GradeFlowRoot "gradeflow-win.log"
$TranscriptStarted = $false
try {
    Start-Transcript -Path $LogPath -Force | Out-Null
    $TranscriptStarted = $true
} catch {
    # Transcript is best-effort only.
}

function Resolve-PythonRunner {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        return @("py", "-3")
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        return @("python")
    }
    throw "Không tìm thấy Python 3.12+ trên PATH."
}

function Resolve-UvRunner {
    $extraDirs = @(
        (Join-Path $env:USERPROFILE ".local\bin"),
        (Join-Path $env:USERPROFILE ".cargo\bin")
    )
    $pyScriptPatterns = @(
        (Join-Path $env:APPDATA "Python\Python*\Scripts"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python*\Scripts")
    )
    foreach ($pat in $pyScriptPatterns) {
        $matches = Get-Item -Path $pat -ErrorAction SilentlyContinue
        foreach ($m in $matches) { $extraDirs += $m.FullName }
    }
    foreach ($d in $extraDirs) {
        if ((Test-Path $d) -and ($env:PATH -notlike "*$d*")) {
            $env:PATH = "$d;$env:PATH"
        }
    }
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        return @($uvCmd.Source)
    }
    # Fallback: invoke uv as a Python module when installed via pip.
    $pyRunner = Resolve-PythonRunner
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($pyRunner.Count -gt 1) {
            & $pyRunner[0] $pyRunner[1] -m uv --version | Out-Null
        } else {
            & $pyRunner[0] -m uv --version | Out-Null
        }
        $uvModOk = ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $prevPref
    }
    if ($uvModOk) {
        return $pyRunner + @("-m", "uv")
    }
    throw "Không tìm thấy công cụ uv (đã kiểm tra PATH, thư mục Scripts và python -m uv)."
}

function Invoke-Native {
    param(
        [string[]]$Command,
        [string[]]$Arguments = @()
    )
    $exe = $Command[0]
    $prefix = if ($Command.Count -gt 1) { $Command[1..($Command.Count - 1)] } else { @() }
    $allArgs = $prefix + $Arguments
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $exe @allArgs
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

try {
    Write-Host "[1/6] Chuẩn bị thư mục dữ liệu và cấu hình mẫu..."
    foreach ($dir in @("input", "output", "data")) {
        New-Item -ItemType Directory -Force -Path (Join-Path $GradeFlowRoot $dir) | Out-Null
    }
    $rulesExample = Join-Path $GradeFlowRoot "config\rules.example.toml"
    $rulesLocal   = Join-Path $GradeFlowRoot "config\rules.toml"
    if ((Test-Path $rulesExample) -and -not (Test-Path $rulesLocal)) {
        Copy-Item $rulesExample $rulesLocal
    }
    $coursesExample = Join-Path $GradeFlowRoot "config\courses.example.toml"
    $coursesLocal   = Join-Path $GradeFlowRoot "config\courses.toml"
    if ((Test-Path $coursesExample) -and -not (Test-Path $coursesLocal)) {
        Copy-Item $coursesExample $coursesLocal
    }

    $pyRunner = Resolve-PythonRunner
    $uvRunner = Resolve-UvRunner
    Write-Host "[OK] Dùng uv: $($uvRunner -join " ")"

    Write-Host "[2/6] Kiểm tra cập nhật phiên bản mới (A-B)..."
    $updateScript = Join-Path $GradeFlowRoot "scripts\self_update.py"
    if ((Test-Path $updateScript) -and ($env:GRADEFLOW_NO_UPDATE -ne "1")) {
        [void](Invoke-Native -Command $pyRunner -Arguments @($updateScript, "--root", $GradeFlowRoot, "--os", "windows"))
    }

    Write-Host "[3/6] Đồng bộ môi trường Python bằng uv..."
    $syncFlag = if (Test-Path (Join-Path $GradeFlowRoot ".gradeflow-release")) { "--no-dev" } else { "--dev" }
    $rc = Invoke-Native -Command $uvRunner -Arguments @("sync", $syncFlag)
    if ($rc -ne 0) {
        throw "Lỗi khi chạy uv sync $syncFlag (mã lỗi: $rc)."
    }

    Write-Host "[4/6] Kiểm tra binary vendor Windows (fzf, gum)..."
    $fetchScript = Join-Path $GradeFlowRoot "scripts\fetch_vendor.py"
    if (Test-Path $fetchScript) {
        $rc = Invoke-Native -Command $pyRunner -Arguments @($fetchScript, "--os", "windows", "--root", $GradeFlowRoot)
        if ($rc -ne 0) {
            throw "Lỗi khi kiểm tra/tải binary vendor Windows (mã lỗi: $rc)."
        }
    }

    Write-Host "[5/6] Kiểm tra lối tắt Desktop (GradeFlow.lnk)..."
    $desktopDir   = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-Path $desktopDir "GradeFlow.lnk"
    $batPath      = Join-Path $GradeFlowRoot "gradeflow.bat"
    $icoPath      = Join-Path $GradeFlowRoot "assets\icons\gradeflow.ico"
    if (-not (Test-Path $shortcutPath)) {
        $shell    = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $shortcut.TargetPath       = $batPath
        $shortcut.WorkingDirectory = $GradeFlowRoot
        $shortcut.Description      = "GradeFlow — Công cụ tổng hợp bảng điểm Excel/SQLite"
        if (Test-Path $icoPath) {
            $shortcut.IconLocation = "$icoPath,0"
        }
        $shortcut.Save()
        Write-Host "[Hoàn tất] Đã tạo lối tắt GradeFlow trên Desktop."
    }

    Write-Host "[6/6] Khởi chạy GradeFlow..."
    $runArgs = @("run", "gradeflow") + $args
    $rc = Invoke-Native -Command $uvRunner -Arguments $runArgs
    if ($rc -ne 0) {
        Write-Host "[Cảnh báo] GradeFlow kết thúc với mã lỗi: $rc" -ForegroundColor Yellow
    }
}
catch {
    Write-Host "" 
    Write-Host "[Lỗi] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Chi tiết log đã được lưu tại: $LogPath" -ForegroundColor Yellow
}
finally {
    if ($TranscriptStarted) {
        try { Stop-Transcript | Out-Null } catch {}
    }
    Write-Host ""
    Read-Host "Nhấn Enter để đóng cửa sổ..." | Out-Null
}
