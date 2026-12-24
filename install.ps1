# ai-orchestra installer for Windows (PowerShell 5.1 or 7).
#
#   irm https://raw.githubusercontent.com/Sarimxxx/ai-orchestra/main/install.ps1 | iex
#
# or, after reading it:  powershell -ExecutionPolicy Bypass -File install.ps1 [-Ref v1.0.0] [-NoApp] [-Uv]
#
# What it does: checks git and Python 3.11+, installs ai-orchestra (with its MCP server) for
# the current user with pip, puts the folder of the 'orchestra' command on the user PATH (only
# if it is missing) and tells you which agent CLIs it found. Unless -NoApp is given it also
# installs the window (pywebview) and adds "ai-orchestra" shortcuts to the desktop and the
# Start menu. Without Python 3.11+, or with -Uv, it uses uv instead of pip: uv keeps a Python
# of its own for ai-orchestra. If uv is missing too, its official installer is run
# (https://astral.sh/uv/install.ps1).
# It needs no admin rights and reads no credentials.
# Keep this file ASCII: Windows PowerShell 5.1 reads BOM-less scripts as ANSI.

param(
    [string]$Ref = "v1.0.0",
    # Skip the window: no pywebview, no shortcuts.
    [switch]$NoApp,
    # Install with uv and its own Python, even if Python is there.
    [switch]$Uv
)

$ErrorActionPreference = "Stop"
$Repo = "https://github.com/Sarimxxx/ai-orchestra"

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "    ok: $Text" -ForegroundColor Green }
function Write-Note([string]$Text) { Write-Host "    $Text" -ForegroundColor Yellow }
function Stop-Install([string]$Text) {
    Write-Host "    error: $Text" -ForegroundColor Red
    throw "ai-orchestra was not installed."
}

function Find-Python {
    # The py launcher picks the newest Python; a bare "python" may be the Store stub.
    foreach ($candidate in @(@("py", "-3"), @("python"), @("python3"))) {
        $exe = $candidate[0]
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        $rest = @($candidate | Select-Object -Skip 1)
        try {
            $version = & $exe @rest -I -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        } catch { continue }
        if ($LASTEXITCODE -ne 0 -or -not $version) { continue }
        $parts = "$version".Trim().Split(".")
        if ([int]$parts[0] -gt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11)) {
            return , (@($exe) + $rest)
        }
    }
    return $null
}

function Find-Uv {
    $found = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { return $found.Source }
    $own = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path $own) { return $own }
    return $null
}

$py = $null
if (-not $Uv) {
    Write-Step "Checking Python 3.11+"
    $py = Find-Python
    if ($py) {
        $pyExe = $py[0]
        $pyArgs = @($py | Select-Object -Skip 1)
        Write-Ok ((& $pyExe @pyArgs --version) -join " ")
    } else {
        Write-Note "not found; uv will bring a Python only for ai-orchestra"
    }
}

Write-Step "Checking git"
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Stop-Install "git was not found. Install it from https://git-scm.com/download/win and run this again."
}
Write-Ok ((git --version) -join " ")

Write-Step "Installing ai-orchestra ($Ref) for the current user"
$extras = "app,mcp"
if ($NoApp) { $extras = "mcp" }
$package = "ai-orchestra[$extras] @ git+$Repo@$Ref"
if ($py) {
    # -P (3.11+): never import modules from the current folder. Not -I: pip must still
    # see the user site to upgrade an existing install cleanly.
    & $pyExe @pyArgs -P -m pip install --user --upgrade --disable-pip-version-check --no-warn-script-location $package
    if ($LASTEXITCODE -ne 0) { Stop-Install "pip failed; the lines above say why." }
} else {
    $uvExe = Find-Uv
    if (-not $uvExe) {
        Write-Note "uv was not found; running its official installer (https://astral.sh/uv/install.ps1)"
        & powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        $uvExe = Find-Uv
        if (-not $uvExe) { Stop-Install "uv could not be installed. Install Python 3.11+ from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), open a new PowerShell window and run this again." }
    }
    # pytest: a project without a .venv of its own is checked with this Python.
    & $uvExe tool install --force --python 3.13 --with pytest $package
    if ($LASTEXITCODE -ne 0) { Stop-Install "uv failed; the lines above say why." }
}
Write-Ok "installed"

Write-Step "Making the 'orchestra' command available"
if ($py) {
    $scripts = (& $pyExe @pyArgs -I -c "import os, sysconfig; print(sysconfig.get_path('scripts', os.name + '_user'))").Trim()
} else {
    $scripts = ((& $uvExe tool dir --bin) -join "").Trim()
}
if (-not [System.IO.Path]::IsPathRooted($scripts) -or -not $scripts.StartsWith($env:USERPROFILE, [StringComparison]::OrdinalIgnoreCase)) {
    Stop-Install "unexpected Scripts folder '$scripts'; PATH was not changed."
}
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$entries = @()
if ($userPath) { $entries = $userPath.Split(";") | Where-Object { $_ } }
if ($entries -contains $scripts) {
    Write-Ok "$scripts is already on your PATH"
} else {
    $entries += $scripts
    [Environment]::SetEnvironmentVariable("Path", ($entries -join ";"), "User")
    Write-Ok "added $scripts to your user PATH"
}
if (($env:Path.Split(";")) -notcontains $scripts) { $env:Path = "$env:Path;$scripts" }

$orchestra = "$scripts\orchestra.exe"
$app = "$scripts\orchestra-app.exe"
if (-not $NoApp) {
    Write-Step "Adding shortcuts to the window"
    if (Test-Path $app) {
        $shell = New-Object -ComObject WScript.Shell
        foreach ($folder in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
            $link = $shell.CreateShortcut((Join-Path $folder "ai-orchestra.lnk"))
            $link.TargetPath = $app
            $link.WorkingDirectory = $env:USERPROFILE
            $link.Description = "ai-orchestra: your AI subscriptions in one window"
            $link.Save()
            Write-Ok "shortcut in $folder"
        }
    } else {
        Write-Note "this version has no window yet ($app not found); no shortcuts added"
    }
}
Write-Host ""
& $orchestra --version
# Older refs have no wizard; fall back to a plain search for the agent CLIs there.
$hasSetup = ((& $orchestra --help) -join "`n") -match "\bsetup\b"
if ($hasSetup) {
    Write-Step "Running the first-run wizard (orchestra setup)"
    Write-Host ""
    # It installs nothing and signs in nowhere: it lists what is left for you to do.
    & $orchestra setup
} else {
    Write-Step "Looking for the agent CLIs"
    $found = 0
    foreach ($cli in @(
            @("claude", "Claude Code", "https://claude.com/claude-code"),
            @("codex", "OpenAI Codex", "https://developers.openai.com/codex/cli"),
            @("agy", "Google Antigravity", "https://antigravity.google"))) {
        if (Get-Command $cli[0] -ErrorAction SilentlyContinue) {
            Write-Ok "$($cli[1]) ($($cli[0]))"
            $found++
        } else {
            Write-Note "not found: $($cli[1]) ($($cli[0])) - optional, see $($cli[2])"
        }
    }
    if ($found -eq 0) { Write-Note "Install and log in to at least one of them before using ai-orchestra." }
}

Write-Host ""
Write-Host "Done. Open a NEW PowerShell window (so it picks up PATH) and run:" -ForegroundColor Green
if ($hasSetup) { Write-Host "    orchestra setup         # again, after installing or signing in to a CLI" }
Write-Host "    orchestra doctor        # checks binaries and logins, spends no quota"
Write-Host "    orchestra status        # quota left in each subscription"
Write-Host "    orchestra ask --tier quick `"Explain this repository in one paragraph`""
if ((-not $NoApp) -and (Test-Path $app)) { Write-Host "    orchestra app           # the window (also on your desktop and in Start)" }
if ($py) { Write-Host "If 'orchestra' is still not found, 'python -m orchestra ...' always works." }
