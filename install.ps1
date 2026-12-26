# Installs Jarvis into this folder. Started by "Install Jarvis.bat". Nothing is installed into Windows itself:
#   runtime\  Python and the installer tool      env\  the packages Jarvis needs
# Run it again at any time to repair or update. To remove Jarvis: delete this folder and the shortcuts.
param([switch]$NoStart, [switch]$NoShortcuts, [switch]$NoGpu, [switch]$NoFreefall)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = $PSScriptRoot
$Runtime = Join-Path $Root "runtime"
$Uv = Join-Path $Runtime "uv.exe"
$Py = Join-Path $Root "env\Scripts\python.exe"
$FreefallCommit = "88520b21c6afdb85ad616d3486ca6cf988a40eeb"     # version 0.3.1
$UvVersion = "0.14.0"
$UvUrl = "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip"
$UvSha = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"

function Say($text) { Write-Host ""; Write-Host "  $text" -ForegroundColor Cyan }
function Stop-Install($text) {
    Write-Host ""; Write-Host "  $text" -ForegroundColor Yellow; Write-Host ""
    exit 1
}
function Invoke-Uv {
    # uv writes its progress to stderr: only the exit code says whether it worked
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & $Uv @args
    $code = $LASTEXITCODE; $ErrorActionPreference = $old
    if ($code -ne 0) { Stop-Install "That step did not work (see the lines above). Check the internet connection and the free disk space, then run Install Jarvis.bat again: it goes on where it stopped." }
}

try {
    Write-Host ""; Write-Host "  JARVIS  -  installation" -ForegroundColor Green
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq "ARM64") { Stop-Install "Jarvis needs 64-bit Windows 10 or 11 on an Intel or AMD processor." }
    if ([Environment]::OSVersion.Version.Build -lt 17763) { Stop-Install "Jarvis needs Windows 10 (version 1809) or newer." }
    if (-not (Test-Path (Join-Path $Root "jarvis.py")) -or $Root -like "*\Temp\*.zip*") { Stop-Install "Unpack the whole zip file first (right click, Extract All), then run Install Jarvis.bat in the new folder." }
    if ($Root.Length -gt 90) { Stop-Install "This folder is too deep for Windows. Move the Jarvis folder to a short place like C:\Jarvis and run this again." }
    $free = (Get-PSDrive -Name $Root.Substring(0, 1)).Free / 1GB
    if ($free -lt 6) { Stop-Install ("Only {0:N1} GB are free on this drive. Jarvis needs about 6 GB with its speech recognizer." -f $free) }
    if (Test-Path $Py) {
        $running = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.ExecutablePath -like (Join-Path $Root "env\*") -or $_.ExecutablePath -like (Join-Path $Runtime "*") }
        if ($running) { Stop-Install "Jarvis is running. Quit it first (tray icon next to the clock, Quit), then run this again." }
    }

    New-Item -ItemType Directory -Force $Runtime | Out-Null
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime "python"
    $env:UV_CACHE_DIR = Join-Path $Runtime "cache"
    $env:UV_PYTHON_INSTALL_BIN = "0"
    $env:UV_PYTHON_INSTALL_REGISTRY = "0"
    $env:UV_NO_CONFIG = "1"
    $env:UV_HTTP_TIMEOUT = "300"
    if ((Test-Path $Uv) -and -not ((& $Uv --version) -like "uv $UvVersion*")) { Remove-Item $Uv }     # an older tool from an earlier install
    if (-not (Test-Path $Uv)) {
        Say "1 of 4  Getting the installer tool (uv)"
        $zip = Join-Path $Runtime "uv.zip"
        Invoke-WebRequest -UseBasicParsing -Uri $UvUrl -OutFile $zip
        if ((Get-FileHash $zip -Algorithm SHA256).Hash.ToLower() -ne $UvSha) { Remove-Item $zip; Stop-Install "The downloaded tool is not the file it should be. Nothing was installed. Try again later." }
        Expand-Archive -Path $zip -DestinationPath $Runtime -Force
        Remove-Item $zip
    }
    Say "2 of 4  Getting Python (only for Jarvis, your own Python is not touched)"
    if (-not (Test-Path $Py)) { Invoke-Uv venv (Join-Path $Root "env") --python 3.14 --managed-python --allow-existing }

    Say "3 of 4  Installing the parts of Jarvis (about 1 GB, some minutes)"
    Invoke-Uv pip install --python $Py --require-hashes -r (Join-Path $Root "requirements.txt")
    $nvidia = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -like "*NVIDIA*" }
    if ($nvidia -and -not $NoGpu) {
        Say "        NVIDIA graphics card found: adding fast speech recognition (about 1 GB more)"
        Invoke-Uv pip install --python $Py --require-hashes -r (Join-Path $Root "requirements-gpu.txt")
    }
    $ff = Join-Path $Runtime "Freefall"
    $ffMark = Join-Path $ff "installed.txt"               # written last: an install that broke off is repaired, a newer version is fetched
    $ffHad = Test-Path "$ff\env\Scripts\python.exe"
    if (-not ($ffHad -and (Test-Path $ffMark) -and ((Get-Content $ffMark -TotalCount 1) -eq $FreefallCommit)) -and -not $NoFreefall) {
        # Freefall (MIT, github.com/walidboulanouar/freefall) is Jarvis's hands on the screen. Without it Jarvis still works.
        Say "        Adding Freefall, the helper that does jobs on the screen (about 100 MB)"
        $tmp = Join-Path $Runtime "ff"
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "https://codeload.github.com/walidboulanouar/freefall/zip/$FreefallCommit" -OutFile "$tmp.zip"
            Expand-Archive -Path "$tmp.zip" -DestinationPath $tmp -Force
            $src = (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName
            New-Item -ItemType Directory -Force "$ff\src" | Out-Null
            Copy-Item "$src\LICENSE", "$src\scripts\brain-lock-windows.txt" $ff -Force
            Copy-Item "$src\src\freefall" "$ff\src" -Recurse -Force
            $ErrorActionPreference = "Continue"
            & $Uv venv "$ff\env" --python 3.14 --managed-python --allow-existing -q
            if ($LASTEXITCODE -eq 0) { & $Uv pip install --python "$ff\env\Scripts\python.exe" --require-hashes -r "$ff\brain-lock-windows.txt" -q }
            $code = $LASTEXITCODE; $ErrorActionPreference = "Stop"
            if ($code -ne 0) { throw "its packages could not be installed" }
            Set-Content -Path $ffMark -Value $FreefallCommit -Encoding ascii
        } catch {
            $ErrorActionPreference = "Stop"
            if (-not $ffHad) { Remove-Item -Recurse -Force "$ff" -ErrorAction SilentlyContinue }      # (one that was there before stays)
            Write-Host "  Freefall could not be added now ($($_.Exception.Message)). Run Install Jarvis.bat again later to add it." -ForegroundColor Yellow
        }
        Remove-Item -Recurse -Force $tmp, "$tmp.zip" -ErrorAction SilentlyContinue
    }
    Remove-Item -Recurse -Force $env:UV_CACHE_DIR -ErrorAction SilentlyContinue

    Say "4 of 4  Checking"
    if (-not (Test-Path "$env:SystemRoot\System32\msvcp140.dll")) {
        Write-Host "  Jarvis also needs Microsoft's Visual C++ Runtime. Windows may ask for permission to install it."
        $vc = Join-Path $Runtime "vc_redist.x64.exe"
        Invoke-WebRequest -UseBasicParsing -Uri "https://aka.ms/vs/17/release/vc_redist.x64.exe" -OutFile $vc
        if ((Get-AuthenticodeSignature $vc).Status -ne "Valid" -or (Get-AuthenticodeSignature $vc).SignerCertificate.Subject -notlike "*Microsoft Corporation*") { Remove-Item $vc; Stop-Install "The Visual C++ Runtime download is not signed by Microsoft, so it was not used." }
        Start-Process $vc -ArgumentList "/install", "/passive", "/norestart" -Wait
        Remove-Item $vc -ErrorAction SilentlyContinue
    }
    & $Py -c "import tkinter, customtkinter, numpy, onnxruntime, ctranslate2, faster_whisper, playwright, pystray, win32api, sounddevice"
    if ($LASTEXITCODE -ne 0) { Stop-Install "Jarvis is installed, but one part does not load (see above). Restart Windows and run this again." }
    if (-not $NoShortcuts) {
        Push-Location $Root
        & $Py -c "from core import shortcuts as s; s.create('Desktop'); s.create('Programs')"
        Pop-Location
    }
    Say "Done. Jarvis is on your desktop and in the Start menu."
    if (-not $NoStart) {
        Write-Host "  Starting the setup window..."
        Start-Process (Join-Path $Root "env\Scripts\pythonw.exe") -ArgumentList "`"$(Join-Path $Root 'jarvis.py')`"", "--gui" -WorkingDirectory $Root
    }
    exit 0
} catch {
    Stop-Install "Something went wrong: $($_.Exception.Message)  Run Install Jarvis.bat again; it goes on where it stopped."
}
