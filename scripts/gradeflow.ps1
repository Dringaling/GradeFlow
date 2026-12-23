#Requires -Version 5.1
<#
.SYNOPSIS
    GradeFlow Windows launcher, installer, A-B updater, and Desktop shortcut creator.
    Uses pure ASCII messages in PowerShell (UTF-8 BOM + CRLF) to avoid console mojibake.
#>

$ErrorActionPreference = "Stop"

# Configure UTF-8 for child processes (Python, fzf, gum).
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
    throw "Khong tim thay Python 3.12+ tren PATH."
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
    throw "Khong tim thay cong cu uv (da kiem tra PATH, thu muc Scripts va python -m uv)."
}

function Invoke-Native {
    param(
        [string[]]$Command,
        [string[]]$Arguments = @()
    )
    $exe = $Command[0]
    [string[]]$allArgs = @()
    if ($Command.Count -gt 1) {
        $allArgs += @($Command[1..($Command.Count - 1)])
    }
    if ($Arguments.Count -gt 0) {
        $allArgs += $Arguments
    }
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $exe @allArgs
        $script:LastNativeExitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

try {
    Write-Host "[1/6] Chuan bi thu muc du lieu va cau hinh mau..."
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
    Write-Host "[OK] Dung uv: $($uvRunner -join " ")"

    Write-Host "[2/6] Kiem tra cap nhat phien ban moi (A-B)..."
    $updateScript = Join-Path $GradeFlowRoot "scripts\self_update.py"
    if ((Test-Path $updateScript) -and ($env:GRADEFLOW_NO_UPDATE -ne "1")) {
        Invoke-Native -Command $pyRunner -Arguments @($updateScript, "--root", $GradeFlowRoot, "--os", "windows")
    }

    Write-Host "[3/6] Dong bo moi truong Python bang uv..."
    $syncFlag = if (Test-Path (Join-Path $GradeFlowRoot ".gradeflow-release")) { "--no-dev" } else { "--dev" }
    Invoke-Native -Command $uvRunner -Arguments @("sync", $syncFlag)
    if ($script:LastNativeExitCode -ne 0) {
        throw "Loi khi chay uv sync $syncFlag (ma loi: $script:LastNativeExitCode)."
    }

    Write-Host "[4/6] Kiem tra binary vendor Windows (fzf, gum)..."
    $fetchScript = Join-Path $GradeFlowRoot "scripts\fetch_vendor.py"
    if (Test-Path $fetchScript) {
        Invoke-Native -Command $pyRunner -Arguments @($fetchScript, "--os", "windows", "--root", $GradeFlowRoot)
        if ($script:LastNativeExitCode -ne 0) {
            throw "Loi khi kiem tra/tai binary vendor Windows (ma loi: $script:LastNativeExitCode)."
        }
    }

    Write-Host "[5/6] Kiem tra loi tat Desktop (GradeFlow.lnk)..."
    $desktopDir   = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-Path $desktopDir "GradeFlow.lnk"
    $ps1Path      = Join-Path $GradeFlowRoot "scripts\gradeflow.ps1"
    $icoPath      = Join-Path $GradeFlowRoot "assets\icons\gradeflow.ico"
    if (-not (Test-Path $shortcutPath)) {
        $shell    = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $wtCmd = Get-Command wt.exe -ErrorAction SilentlyContinue
        if ($wtCmd) {
            $shortcut.TargetPath = $wtCmd.Source
            $shortcut.Arguments  = "-d `"$GradeFlowRoot`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$ps1Path`""
        } else {
            $shortcut.TargetPath = "powershell.exe"
            $shortcut.Arguments  = "-NoProfile -ExecutionPolicy Bypass -File `"$ps1Path`""
        }
        $shortcut.WorkingDirectory = $GradeFlowRoot
        $shortcut.Description      = "GradeFlow - Cong cu tong hop bang diem Excel/SQLite"
        if (Test-Path $icoPath) {
            $shortcut.IconLocation = "$icoPath,0"
        }
        $shortcut.Save()
        Write-Host "[Hoan tat] Da tao loi tat GradeFlow tren Desktop."
    }

    Write-Host "[6/6] Khoi chay GradeFlow..."
    $runArgs = @("run", "gradeflow") + $args
    Invoke-Native -Command $uvRunner -Arguments $runArgs
    if ($script:LastNativeExitCode -ne 0) {
        Write-Host "[Canh bao] GradeFlow ket thuc voi ma loi: $script:LastNativeExitCode" -ForegroundColor Yellow
    }
}
catch {
    Write-Host ""
    Write-Host "[Loi] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Chi tiet log da duoc luu tai: $LogPath" -ForegroundColor Yellow
}
finally {
    if ($TranscriptStarted) {
        try { Stop-Transcript | Out-Null } catch {}
    }
    Write-Host ""
    Read-Host "Nhan Enter de dong cua so..." | Out-Null
}
