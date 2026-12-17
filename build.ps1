# Build a portable release zip for Windows.
#
# Output:
#   dist\MADMidiPlayer\MADMidiPlayer.exe   (plus _internal\ with the runtime)
#   dist\MADMidiPlayer-<version>-win64.zip
#
# The zip is "extract and run": settings.ini / presets.ini are created next to
# the exe on first run (see midivis/config.py: project_dir). Put MIDI files in
# the same folder as the exe - the launcher lists *.mid / *.midi from there.
#
# Usage:  .\build.ps1

$ErrorActionPreference = "Continue"   # PyInstaller 把 INFO 打到 stderr，别让它中断
$root = $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "missing .venv; create it first:"
    Write-Host "  C:\Python314\python.exe -m venv .venv"
    Write-Host "  .venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller"
    exit 1
}

$version = (& $python -c "import midivis; print(midivis.__version__)").Trim()
Write-Host "version: $version"

& $python -m PyInstaller --noconfirm --clean --onedir `
    --name MADMidiPlayer `
    --paths "$root" `
    --add-data "$root\fonts;fonts" `
    --distpath "$root\dist" `
    --workpath "$root\build\pyinstaller" `
    --specpath "$root\build" `
    "$root\packaging\entry.py"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$out = Join-Path $root "dist\MADMidiPlayer"
$zip = Join-Path $root "dist\MADMidiPlayer-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }

# Compress-Archive can fail on the freshly built tree (the files are briefly
# locked by Defender / the indexer), so retry a couple of times.
$attempt = 0
while ($true) {
    $attempt++
    try {
        Compress-Archive -Path (Join-Path $out "*") -DestinationPath $zip `
            -CompressionLevel Optimal
        break
    } catch {
        if ($attempt -ge 3) { throw }
        Write-Host "zip attempt $attempt failed, retrying..."
        Start-Sleep -Seconds 2
    }
}

$size = (Get-Item $zip).Length / 1MB
Write-Host ("done: {0} ({1:N1} MB)" -f $zip, $size)
