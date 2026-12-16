<#
.SYNOPSIS
    Build Framework System Tool for Windows: tests, PyInstaller, then the installer.

.DESCRIPTION
    Run from the repository root in an ordinary (non-elevated) PowerShell:

        powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1

    Uses a private virtual environment in .venv-build so nothing is installed
    into your global Python. Output:

        dist\FrameworkSystemTool\FrameworkSystemTool.exe       the app, unpacked
        packaging\output\FrameworkSystemTool-Setup-<ver>.exe   the installer

.PARAMETER SkipInstaller
    Stop after PyInstaller. Useful for running the exe straight from dist\.

.PARAMETER SkipTests
    Skip the parser and fan curve tests. Not recommended.

.PARAMETER Python
    Python launcher selector, default "3.12". Needs a python.org build, which
    includes Tk. The Microsoft Store Python works too.

.PARAMETER PythonExe
    Use this Python executable instead of the py launcher. CI passes "python",
    because the runner's Python is on PATH but not registered with py.
#>
param(
    [switch]$SkipInstaller,
    [switch]$SkipTests,
    [string]$Python = "3.12",
    [string]$PythonExe = ""
)

# Under CI nothing may wait for keyboard input.
$Unattended = [bool]$env:CI

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step($message) { Write-Host "`n==> $message" -ForegroundColor Cyan }

# --- version, from the one place it is defined --------------------------------
$init = Get-Content "framework_system_tool\__init__.py" -Raw
if ($init -notmatch '__version__\s*=\s*"([^"]+)"') { throw "Could not read __version__" }
$Version = $Matches[1]
Write-Host "Framework System Tool $Version"

# --- Python and the build environment -----------------------------------------
Step "Preparing the build environment"
$venv = Join-Path $Root ".venv-build"
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    if ($PythonExe) {
        & $PythonExe -m venv $venv
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        & py "-$Python" -m venv $venv
    } else {
        & python -m venv $venv
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create a virtual environment. Install Python $Python from python.org (tick 'tcl/tk and IDLE')."
    }
}
$py = "$venv\Scripts\python.exe"
& $py -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) { throw "This Python has no tkinter. Reinstall it from python.org with 'tcl/tk and IDLE' ticked." }
& $py -m pip install --quiet --upgrade pip
& $py -m pip install --quiet -e ".[build]"
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# --- tests that need no display or hardware -----------------------------------
if (-not $SkipTests) {
    Step "Running parser, safety and fan curve tests"
    foreach ($suite in "parsers", "safety", "fancurve") {
        & $py "tests\test_$suite.py"
        if ($LASTEXITCODE -ne 0) { throw "$suite tests failed" }
    }
}

# --- PyInstaller ---------------------------------------------------------------
Step "Building with PyInstaller"
& $py -m PyInstaller packaging\framework_system_tool.spec --clean --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$exe = "dist\FrameworkSystemTool\FrameworkSystemTool.exe"
if (-not (Test-Path $exe)) { throw "PyInstaller reported success but $exe is missing" }
Write-Host "Built $exe"

Step "Self-test of the built exe (reads only, no settings saved)"
$p = Start-Process $exe -ArgumentList "--self-test" -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "The built exe failed its self-test. See %APPDATA%\FrameworkSystemTool\logs." }
Write-Host "Self-test passed"

if ($SkipInstaller) { exit 0 }

# --- Inno Setup ----------------------------------------------------------------
Step "Building the installer"
$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 7\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

if (-not $iscc) {
    Write-Host "Inno Setup was not found."
    if ($Unattended) { throw "Inno Setup is not installed on this machine." }
    $answer = Read-Host "Install Inno Setup 6 with WinGet now? [Y/n]"
    if ($answer -eq "" -or $answer -match "^[Yy]") {
        winget install --id JRSoftware.InnoSetup --exact --source winget --scope user `
            --accept-source-agreements --accept-package-agreements
        $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    }
    if (-not (Test-Path $iscc)) { throw "ISCC.exe not found. Install Inno Setup 6 and run this again." }
}

& $iscc "/DAppVersion=$Version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }

$setup = "packaging\output\FrameworkSystemTool-Setup-$Version.exe"
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash
Step "Done"
Write-Host "Installer: $setup"
Write-Host "SHA-256:   $hash"
