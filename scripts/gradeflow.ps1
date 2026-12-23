#Requires -Version 5.1
<#
.SYNOPSIS
    GradeFlow Windows launcher, installer, A-B updater, and Desktop shortcut creator.
    Configures UTF-8 and ANSI colors so fzf/gum and Vietnamese text render cleanly.
#>

$ErrorActionPreference = "Stop"

# Ensure UTF-8 encoding for Vietnamese characters and fzf/gum rendering.
cmd /c "chcp 65001 >nul"
[Console]::InputEncoding  = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = "1"
$env:PATH = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:PATH"

$GradeFlowRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $GradeFlowRoot

function Wait-ForEnter {
    Write-Host ""
    Read-Host "Nhấn Enter để đóng cửa sổ..." | Out-Null
}

try {
    # 1. Ensure runtime directories and bootstrap local configs from *.example.toml.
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

    # 2. Auto-update A-B from latest GitHub release (skipped in dev or GRADEFLOW_NO_UPDATE=1).
    $updateScript = Join-Path $GradeFlowRoot "scripts\self_update.py"
    if ((Test-Path $updateScript) -and ($env:GRADEFLOW_NO_UPDATE -ne "1")) {
        $pyCmd = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
        if ($pyCmd -eq "py") {
            & py -3 $updateScript --root $GradeFlowRoot --os windows
        } else {
            & python $updateScript --root $GradeFlowRoot --os windows
        }
    }

    # 3. Sync Python environment and verify bundled Windows vendor binaries.
    $syncFlag = if (Test-Path (Join-Path $GradeFlowRoot ".gradeflow-release")) { "--no-dev" } else { "--dev" }
    & uv sync $syncFlag
    if ($LASTEXITCODE -ne 0) {
        throw "Lỗi khi chạy 'uv sync $syncFlag'."
    }

    $fetchScript = Join-Path $GradeFlowRoot "scripts\fetch_vendor.py"
    if (Test-Path $fetchScript) {
        & uv run python $fetchScript --os windows --root $GradeFlowRoot
    }

    # 4. Create Desktop shortcut GradeFlow.lnk with gradeflow.ico on first run.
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

    # 5. Launch interactive GradeFlow CLI.
    & uv run gradeflow @args
}
catch {
    Write-Host "[Lỗi] $($_.Exception.Message)" -ForegroundColor Red
}
finally {
    Wait-ForEnter
}
