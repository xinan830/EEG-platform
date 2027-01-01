# build_release.ps1 - Brain Platform one-click release build
# Usage: run from brain-platform root directory
#   powershell -ExecutionPolicy Bypass -File build_release.ps1
#
# Output: dist\BrainPlatform-Release\
#   BrainPlatform.exe   (WPF single-file executable)
#   backend\            (PyInstaller backend)
#   storage\            (legacy portable data location; normal install uses %LOCALAPPDATA%)

param(
    [string]$OutputDirectory = "",
    [string]$SdkSourcePath = "",
    [switch]$IncludeSourceModel,
    [switch]$PreflightOnly,
    [switch]$IncludeBuiltInDemo,
    [string]$BuiltInRecordingSourcePath = "",
    [switch]$SkipGovernanceChecks
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
$Root          = $PSScriptRoot
$BackendDir    = Join-Path $Root "backend"
$DesktopDir    = Join-Path $Root "desktop-client"
$OutDir        = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $Root "dist\BrainPlatform-Release"
} else {
    [System.IO.Path]::GetFullPath($OutputDirectory)
}
$BackendOutDir = Join-Path $OutDir "backend"
$SdkOutDir     = Join-Path $OutDir "sdk"
$StorageOutDir = Join-Path $OutDir "storage"

$VenvPython    = Join-Path $BackendDir ".venv\Scripts\python.exe"
$EntryScript   = Join-Path $BackendDir "app\server_entry.py"
$SourceModelSourceDir = Join-Path $BackendDir "app\assets\source_model"
$SourceModelVerifier = Join-Path $BackendDir "scripts\verify_source_model_bundle.py"
$CsprojPath    = Join-Path $DesktopDir "BrainPlatform.Desktop\BrainPlatform.Desktop.csproj"
$DefaultSdk    = Join-Path $Root "..\ANT-Amplify\Ant SDK\windows\64bit\eego-SDK.dll"
$SdkPath       = if ([string]::IsNullOrWhiteSpace($SdkSourcePath)) { $DefaultSdk } else { [System.IO.Path]::GetFullPath($SdkSourcePath) }
$BuiltInDemoSource = if ([string]::IsNullOrWhiteSpace($BuiltInRecordingSourcePath)) { "" } else { [System.IO.Path]::GetFullPath($BuiltInRecordingSourcePath) }

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
function Step([string]$msg) {
    Write-Host ""
    Write-Host "==================================================" -ForegroundColor Cyan
    Write-Host "  $msg" -ForegroundColor Cyan
    Write-Host "==================================================" -ForegroundColor Cyan
}

function Require([string]$path, [string]$hint) {
    if (-not (Test-Path $path)) {
        Write-Host "ERROR: Not found: $path" -ForegroundColor Red
        Write-Host "       $hint" -ForegroundColor Yellow
        exit 1
    }
}

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------
Step "Pre-flight checks"

Require $VenvPython  "Create venv first: python -m venv backend\.venv then install deps"
Require $EntryScript "backend\app\server_entry.py is missing"
Require $CsprojPath  "desktop-client project file not found"

$SourceModelBundleIncluded = $false
if ($IncludeSourceModel) {
    if (-not (Test-Path -LiteralPath $SourceModelSourceDir -PathType Container)) {
        throw "Source-model release is blocked: missing $SourceModelSourceDir"
    }
    & $VenvPython $SourceModelVerifier $SourceModelSourceDir
    if ($LASTEXITCODE -ne 0) { throw "Source-model release is blocked: asset integrity, redistribution approval, or independent validation approval is incomplete" }
    $SourceModelBundleIncluded = $true
}

Require $SdkPath     "Provide -SdkSourcePath with the licensed x64 eego-SDK.dll"
if ($IncludeBuiltInDemo) {
    Require $BuiltInDemoSource "Provide -BuiltInRecordingSourcePath with one complete WPF recording directory"
}

& $VenvPython -c "import sys, pyedflib; assert (3, 10) <= sys.version_info[:2] < (3, 13); assert pyedflib.__version__ == '0.1.42'"
if ($LASTEXITCODE -ne 0) { throw "Backend requires Python 3.10-3.12 and pyEDFlib 0.1.42; run uv sync --project backend --python 3.12 --extra dev" }

if (-not $SkipGovernanceChecks) {
    & $VenvPython (Join-Path $BackendDir "scripts\check_architecture_governance.py") --with-desktop
    if ($LASTEXITCODE -ne 0) { throw "Release blocked by architecture governance checks." }
}

# Check / install PyInstaller into venv
if ($PreflightOnly) {
    Write-Host "Template localization bundle included: $SourceModelBundleIncluded"
    Write-Host "SpikeNet2 weights excluded. Provision authorized weights separately."
    Require (Join-Path $Root "THIRD_PARTY_NOTICES.txt") "Restore third-party notices before publishing."
    & $VenvPython -m PyInstaller --version
    if ($LASTEXITCODE -ne 0) { throw "Install PyInstaller in the backend environment before packaging." }
    & dotnet --version
    if ($LASTEXITCODE -ne 0) { throw "Install the desktop .NET SDK before packaging." }
    Write-Host "Build prerequisites checked. No installer built or tested."
    return
}
& $VenvPython -m PyInstaller --version 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Step "Installing PyInstaller into venv"
    & $VenvPython -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { Write-Host "pip install failed" -ForegroundColor Red; exit 1 }
}

Write-Host "Python : $VenvPython" -ForegroundColor Green
Write-Host "Output : $OutDir"     -ForegroundColor Green

# ---------------------------------------------------------------------------
# Clean previous build
# ---------------------------------------------------------------------------
Step "Cleaning previous output"
if (Test-Path $OutDir) { Remove-Item -Recurse -Force $OutDir }
New-Item -ItemType Directory -Force -Path $OutDir        | Out-Null
New-Item -ItemType Directory -Force -Path $SdkOutDir    | Out-Null
New-Item -ItemType Directory -Force -Path $StorageOutDir | Out-Null
New-Item -ItemType Directory -Force -Path "$StorageOutDir\recordings" | Out-Null
New-Item -ItemType Directory -Force -Path "$StorageOutDir\artifacts"  | Out-Null
Write-Host "Done" -ForegroundColor Green

Step "Copy licensed ANT/eego SDK"
Copy-Item -LiteralPath $SdkPath -Destination (Join-Path $SdkOutDir "eego-SDK.dll") -Force
Write-Host "SDK packaged -> $SdkOutDir\eego-SDK.dll" -ForegroundColor Green

# ---------------------------------------------------------------------------
# Step 1: PyInstaller - package Python backend
# ---------------------------------------------------------------------------
Step "Step 1/3 - PyInstaller: package Python backend"

$SourceModelRequiredFiles = @(
    "fsaverage-bem-sol.fif", "fsaverage-src.fif", "fsaverage-trans.fif",
    "LICENSE_NOTICE.txt", "validation_report.json", "manifest.json"
)
$PyiSourceModelArgs = @()
if ($SourceModelBundleIncluded) {
    $PyiSourceModelArgs = @("--add-data", "$SourceModelSourceDir;app/assets/source_model")
}

$PyiWork = Join-Path $Root "dist\_pyibuild"
$PyiModuleWork = Join-Path $PyiWork "brain_backend"
New-Item -ItemType Directory -Force -Path $PyiModuleWork | Out-Null

Push-Location $BackendDir
try {
    & $VenvPython -m PyInstaller `
        --onedir `
        --name brain_backend `
        --distpath $BackendOutDir `
        --workpath $PyiWork `
        --noconfirm `
        --clean `
        --log-level WARN `
        --additional-hooks-dir pyinstaller_hooks `
        --collect-submodules app `
        --collect-submodules mne `
        --collect-submodules pyedflib `
        --collect-submodules yasa `
        --collect-submodules lightgbm `
        --collect-submodules antropy `
        --hidden-import hmmlearn._hmmc `
        --copy-metadata hmmlearn `
        --collect-submodules mne_icalabel `
        --collect-data app `
        --collect-data mne `
        --collect-data yasa `
        --collect-data lspopt `
        --collect-data mne_icalabel `
        --collect-binaries lightgbm `
        $PyiSourceModelArgs `
        --hidden-import app.main `
        $EntryScript
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
} finally {
    Pop-Location
}

# PyInstaller writes to <distpath>\brain_backend\ - flatten one level
$PyiOut = Join-Path $BackendOutDir "brain_backend"
if (Test-Path $PyiOut) {
    Get-ChildItem $PyiOut | Move-Item -Destination $BackendOutDir -Force
    Remove-Item $PyiOut -Recurse -Force
}

$RequiredBackendAssets = @(
    "clf_eeg_lgb_0.5.0.joblib",
    "clf_eeg+eog_lgb_0.5.0.joblib",
    "clf_eeg+emg_lgb_0.5.0.joblib",
    "clf_eeg+eog+emg_lgb_0.5.0.joblib",
    "ICLabelNet.onnx",
    "onnxruntime_pybind11_state.pyd",
    "onnxruntime_providers_shared.dll",
    "lib_lightgbm.dll"
)
$PackagedBackendFiles = Get-ChildItem -LiteralPath $BackendOutDir -File -Recurse
foreach ($assetName in $RequiredBackendAssets) {
    if (-not ($PackagedBackendFiles | Where-Object Name -EQ $assetName | Select-Object -First 1)) {
        throw "Packaged backend is missing required scientific runtime asset: $assetName"
    }
}
$RequiredBackendPaths = @(
    "_internal\scipy\stats\_distn_infrastructure.py"
)
foreach ($relativePath in $RequiredBackendPaths) {
    if (-not (Test-Path -LiteralPath (Join-Path $BackendOutDir $relativePath) -PathType Leaf)) {
        throw "Packaged backend is missing required Python 3.12.0 runtime source: $relativePath"
    }
}

$HmmNativeDirectory = Join-Path $BackendOutDir "_internal\hmmlearn"
if (-not (Test-Path -LiteralPath $HmmNativeDirectory -PathType Container) -or
    -not (Get-ChildItem -LiteralPath $HmmNativeDirectory -Filter "_hmmc*.pyd" -File | Select-Object -First 1)) {
    throw "Packaged backend is missing the hmmlearn native extension"
}

$SourceModelDir = Join-Path $BackendOutDir "_internal\app\assets\source_model"
if ($SourceModelBundleIncluded) {
    foreach ($assetName in $SourceModelRequiredFiles) {
        Require (Join-Path $SourceModelDir $assetName) "Packaged source_model is missing required file: $assetName"
    }
    & $VenvPython $SourceModelVerifier $SourceModelDir
    if ($LASTEXITCODE -ne 0) { throw "Packaged source_model bundle or SHA-256 verification failed" }
    $PackagedCortex = Join-Path $BackendOutDir "_internal\app\assets\topomap_3d\fsaverage_ico5_cortex_v1.npz"
    Require $PackagedCortex "Packaged fsaverage display surface is missing"
    $PackagedModelManifest = Get-Content -LiteralPath (Join-Path $SourceModelDir "manifest.json") -Raw | ConvertFrom-Json
    $PackagedCortexDigest = (Get-FileHash -LiteralPath $PackagedCortex -Algorithm SHA256).Hash
    if ($PackagedCortexDigest -ne $PackagedModelManifest.geometry.display_surface_sha256) {
        throw "Packaged fsaverage display surface SHA-256 does not match the authorized model"
    }
} elseif (Test-Path -LiteralPath $SourceModelDir -PathType Container) {
    Remove-Item -LiteralPath $SourceModelDir -Recurse -Force
    Write-Host "Excluded unapproved source_model assets from normal release bundle" -ForegroundColor Yellow
}

$BackendExe = Join-Path $BackendOutDir "brain_backend.exe"
Require $BackendExe "PyInstaller did not produce the backend executable"

Write-Host "Backend packaged -> $BackendOutDir" -ForegroundColor Green

Step "Backend smoke test"
$SmokePort = 18000
$SmokeInfo = [System.Diagnostics.ProcessStartInfo]::new()
$SmokeInfo.FileName = $BackendExe
$SmokeInfo.WorkingDirectory = $BackendOutDir
$SmokeInfo.UseShellExecute = $false
$SmokeInfo.CreateNoWindow = $true
$SmokeInfo.RedirectStandardOutput = $true
$SmokeInfo.RedirectStandardError = $true
$SmokeInfo.EnvironmentVariables["BRAIN_BACKEND_PORT"] = "$SmokePort"
$SmokeInfo.EnvironmentVariables["BRAIN_STORAGE_ROOT"] = $StorageOutDir
$BackendProcess = [System.Diagnostics.Process]::Start($SmokeInfo)
$BackendStdoutTask = $BackendProcess.StandardOutput.ReadToEndAsync()
$BackendStderrTask = $BackendProcess.StandardError.ReadToEndAsync()
try {
    $healthy = $false
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        if ($BackendProcess.HasExited) {
            $BackendProcess.WaitForExit()
            $stdout = $BackendStdoutTask.GetAwaiter().GetResult()
            $stderr = $BackendStderrTask.GetAwaiter().GetResult()
            throw "Packaged backend exited before becoming healthy (exit code $($BackendProcess.ExitCode)).`nstdout:`n$stdout`nstderr:`n$stderr"
        }
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:$SmokePort/api/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) { $healthy = $true; break }
        } catch { Start-Sleep -Milliseconds 300 }
    }
    if (-not $healthy) {
        if (-not $BackendProcess.HasExited) {
            $BackendProcess.Kill()
            $BackendProcess.WaitForExit()
        }
        $stdout = $BackendStdoutTask.GetAwaiter().GetResult()
        $stderr = $BackendStderrTask.GetAwaiter().GetResult()
        throw "Packaged backend health check timed out after 20 seconds.`nstdout:`n$stdout`nstderr:`n$stderr"
    }
    Write-Host "Backend health check passed" -ForegroundColor Green
} finally {
    if (-not $BackendProcess.HasExited) {
        Stop-Process -Id $BackendProcess.Id -Force
        $BackendProcess.WaitForExit()
    }
}

# ---------------------------------------------------------------------------
# Step 2: dotnet publish - WPF desktop client (single-file, self-contained)
# ---------------------------------------------------------------------------
Step "Step 2/3 - dotnet publish: WPF desktop client"

dotnet publish $CsprojPath `
    --configuration Release `
    --runtime win-x64 `
    --self-contained true `
    -p:PublishSingleFile=true `
    -p:IncludeNativeLibrariesForSelfExtract=true `
    -p:EnableCompressionInSingleFile=true `
    --output $OutDir

if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed" }

Write-Host "WPF published -> $OutDir" -ForegroundColor Green

if ($IncludeBuiltInDemo) {
    Step "Include built-in demo project and recording"
    $demoRecordingName = Split-Path -Leaf $BuiltInDemoSource
    $demoDestination = Join-Path $OutDir ("built-in-demo\recordings\" + $demoRecordingName)
    if (Test-Path $demoDestination) { Remove-Item -Recurse -Force $demoDestination }
    New-Item -ItemType Directory -Force -Path (Split-Path $demoDestination -Parent) | Out-Null
    Copy-Item -LiteralPath $BuiltInDemoSource -Destination $demoDestination -Recurse -Force
    Require (Join-Path $demoDestination "manifest.json") "Built-in demo recording is missing manifest.json"
    Require (Join-Path $demoDestination "samples-000001.bin") "Built-in demo recording is missing sample data"
    # Windows PowerShell 5.1 can select the wrong Concat overload for chars;
    # joining an explicit char array is stable and keeps the script UTF-8-safe.
    $builtInRecordingName = -join @([char]0x5185, [char]0x7F6E, [char]0x6570, [char]0x636E)
    $builtInDisplay = [ordered]@{
        displayName = $builtInRecordingName
        subjectCode = ""
        subjectName = ""
        subjectId = $null
        subjectSex = $null
        ageAtRecordingYears = $null
    } | ConvertTo-Json
    [System.IO.File]::WriteAllText(
        (Join-Path $demoDestination "recording-display.json"),
        $builtInDisplay,
        [System.Text.UTF8Encoding]::new($false))
    Write-Host "Built-in demo -> $demoDestination" -ForegroundColor Green
}

# ---------------------------------------------------------------------------
# Step 3: Cleanup temp files
# ---------------------------------------------------------------------------
Step "Step 3/3 - Cleanup"

if (Test-Path $PyiWork) { Remove-Item -Recurse -Force $PyiWork }
Get-ChildItem $OutDir -Filter "*.pdb" | Remove-Item -Force

Write-Host "Done" -ForegroundColor Green

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
Step "Build complete!"
Write-Host ""
Write-Host "Release folder: $OutDir" -ForegroundColor Yellow
Write-Host ""
Write-Host "Contents:" -ForegroundColor White
Get-ChildItem $OutDir | Format-Table Name, Length, LastWriteTime
