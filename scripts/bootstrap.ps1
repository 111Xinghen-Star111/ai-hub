[CmdletBinding()]
param([string]$Python='python.exe',[switch]$WithInstaller)
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$work=Join-Path $projectRoot '.work'
foreach($name in @('tmp','pip-cache','nsis')) {
    [void](New-Item -ItemType Directory -Force -Path (Join-Path $work $name))
}
$env:TEMP=Join-Path $work 'tmp'
$env:TMP=$env:TEMP
$env:PIP_CACHE_DIR=Join-Path $work 'pip-cache'
$env:PIP_DISABLE_PIP_VERSION_CHECK='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$venv=Join-Path $projectRoot '.venv'
$venvPython=Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $venvPython)) {
    & $Python -c "import struct, sys; assert sys.version_info[:2] == (3, 11) and struct.calcsize('P') == 8, 'This lock is for Python 3.11 x64'"
    if ($LASTEXITCODE) { throw 'Python 3.11 x64 required' }
    & $Python -m venv $venv
    if ($LASTEXITCODE) { throw 'Virtual environment creation failed' }
}
& $venvPython -m pip install -r (Join-Path $projectRoot 'requirements.lock')
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
if ($WithInstaller) {
    $archive=Join-Path $work 'nsis\nsis-3.0.4.1.7z'
    if (!(Test-Path -LiteralPath $archive)) {
        Invoke-WebRequest -Uri 'https://github.com/electron-userland/electron-builder-binaries/releases/download/nsis-3.0.4.1/nsis-3.0.4.1.7z' -OutFile $archive -TimeoutSec 90
    }
    $expected='VKMiizYdmNdJOWpRGz4trl4lD++BvYP2irAXpMilheUP0pc93iKlWAoP843Vlraj8YG19CVn0j+dCo/hURz9+Q=='
    $sha=[Security.Cryptography.SHA512]::Create()
    try { $actual=[Convert]::ToBase64String($sha.ComputeHash([IO.File]::ReadAllBytes($archive))) } finally {$sha.Dispose()}
    if ($actual -ne $expected) {throw 'NSIS archive checksum mismatch'}
    $dir=Join-Path $work 'nsis'
    $seven=Get-Command 7z.exe -ErrorAction SilentlyContinue
    $standard=Join-Path $env:ProgramFiles '7-Zip\7z.exe'
    if ($seven) { & $seven.Source x -y "-o$dir" $archive }
    elseif (Test-Path -LiteralPath $standard) { & $standard x -y "-o$dir" $archive }
    else { & tar.exe -xf $archive -C $dir }
    if ($LASTEXITCODE -or !(Test-Path -LiteralPath (Join-Path $dir 'Bin\makensis.exe'))) {throw 'NSIS extraction failed'}
}
