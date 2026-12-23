param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$deps = Join-Path $PSScriptRoot ".deps"
New-Item -ItemType Directory -Force -Path $deps | Out-Null

if ($Force -or -not (Test-Path (Join-Path $deps "imageio_ffmpeg"))) {
    Write-Host "Installing Pillow and imageio-ffmpeg into .deps ..."
    python -m pip install --upgrade --target $deps Pillow imageio-ffmpeg
}

$env:PYTHONPATH = $deps
python -c "import imageio_ffmpeg, PIL; print('ffmpeg:', imageio_ffmpeg.get_ffmpeg_exe()); print('pillow:', PIL.__version__)"
