param(
    [switch]$AddStartup,
    [switch]$SkipSetup
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$srcSkin = Join-Path $repoRoot "CabinDash"
$rmSkins = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "Rainmeter\Skins"
$dstSkin = Join-Path $rmSkins "CabinDash"

if (-not (Test-Path $srcSkin)) {
    throw "CabinDash folder not found at $srcSkin"
}

Write-Host "Installing CabinDash into $dstSkin ..." -ForegroundColor Cyan
New-Item -ItemType Directory -Path $dstSkin -Force | Out-Null

# Preserve existing config.json and Data/ contents if upgrading
$existingConfig = Join-Path $dstSkin "@Resources\config.json"
$hadConfig = Test-Path $existingConfig

# Copy skins, scripts, fonts, extension
Get-ChildItem $srcSkin -Recurse | ForEach-Object {
    $rel = $_.FullName.Substring($srcSkin.Length).TrimStart('\')
    if ($rel -match '^@Resources\\Data\\' -and $_.Name -ne '.gitkeep') { return }
    if ($rel -eq '@Resources\config.json') { return }
    $target = Join-Path $dstSkin $rel
    if ($_.PSIsContainer) {
        New-Item -ItemType Directory -Path $target -Force | Out-Null
    } else {
        New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
        Copy-Item -LiteralPath $_.FullName -Destination $target -Force
    }
}

# Initialize config.json from example if not present
if (-not $hadConfig) {
    Copy-Item (Join-Path $dstSkin "@Resources\config.example.json") $existingConfig
    Write-Host "Created @Resources\config.json from config.example.json"
} else {
    Write-Host "Preserved existing @Resources\config.json"
}

# Auto-detect pythonw.exe and update Theme.inc
$pythonw = $null
foreach ($cmd in @("pythonw", "python", "py")) {
    $found = Get-Command $cmd -ErrorAction SilentlyContinue
    if ($found) {
        if ($cmd -eq "pythonw") {
            $pythonw = $found.Source
            break
        }
        try {
            $exe = & $found.Source -c "import sys; print(sys.executable)" 2>$null
            if ($exe) {
                $candidate = Join-Path (Split-Path $exe.Trim()) "pythonw.exe"
                if (Test-Path $candidate) {
                    $pythonw = $candidate
                    break
                }
            }
        } catch {}
    }
}

$themePath = Join-Path $dstSkin "@Resources\Theme.inc"
if ($pythonw -and (Test-Path $themePath)) {
    $themeTxt = Get-Content $themePath -Raw
    $themeTxt = $themeTxt -replace '(?m)^PythonwPath=.*$', "PythonwPath=$pythonw"
    Set-Content -Path $themePath -Value $themeTxt -Encoding UTF8
    Write-Host "Set PythonwPath = $pythonw"
} else {
    Write-Warning "Could not auto-detect pythonw.exe. Update PythonwPath in @Resources\Theme.inc manually."
}

# Optional Windows Startup shortcut for silent background service
if ($AddStartup -and $pythonw) {
    $startupDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
    $vbsPath = Join-Path $startupDir "CabinDashService.vbs"
    $svcPath = Join-Path $dstSkin "@Resources\Scripts\cabindash_service.py"
    $vbs = "Set WshShell = CreateObject(""WScript.Shell"")`r`nWshShell.Run """"""$pythonw"""" """"$svcPath"""""", 0, False`r`n"
    Set-Content -Path $vbsPath -Value $vbs -Encoding UTF8
    Write-Host "Added Windows startup launcher: $vbsPath"
}

# Refresh Rainmeter and activate default widgets
$rmExe = "C:\Program Files\Rainmeter\Rainmeter.exe"
if (Test-Path $rmExe) {
    & $rmExe !RefreshApp
    Start-Sleep -Seconds 2
    & $rmExe !ActivateConfig "CabinDash\GitHub" "GitHub.ini"
    Start-Sleep -Milliseconds 300
    & $rmExe !ActivateConfig "CabinDash\Kaggle" "Kaggle.ini"
    Start-Sleep -Milliseconds 300
    & $rmExe !ActivateConfig "CabinDash\Notebooks" "Notebooks.ini"
    Start-Sleep -Milliseconds 300
    & $rmExe !SaveSettings
    Write-Host "Activated GitHub, Kaggle, and Notebooks skins in Rainmeter!" -ForegroundColor Green
} else {
    Write-Warning "Rainmeter not found at $rmExe. Install Rainmeter and refresh manually."
}

if (-not $SkipSetup -and $pythonw) {
    $setupScript = Join-Path $dstSkin "@Resources\Scripts\cabindash_setup.py"
    Start-Process -FilePath $pythonw -ArgumentList "`"$setupScript`""
}

Write-Host "`nDone! Click the ✦ icon on any widget to open the Theme Customizer." -ForegroundColor Green
