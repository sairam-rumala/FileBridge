param([ValidateSet('Folder','SingleFile')][string]$Mode = 'Folder')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($env:OS -ne 'Windows_NT') { throw 'Build Windows executables on Windows.' }
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Tests failed. Build was not produced.' }
$spec = if ($Mode -eq 'Folder') { 'packaging/LANShare_onedir.spec' } else { 'packaging/LANShare.spec' }
python -m PyInstaller --clean --noconfirm $spec
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
if ($Mode -eq 'Folder') {
    if (-not (Test-Path 'dist/FileBridge/FileBridge.exe')) { throw 'Folder EXE is missing.' }
    if (-not (Test-Path 'dist/FileBridge/_internal')) { throw 'The _internal runtime folder is missing.' }
    Compress-Archive -Path 'dist/FileBridge' -DestinationPath 'dist/FileBridge-Windows-Folder.zip' -Force
    Write-Host 'Distribute dist/FileBridge-Windows-Folder.zip. Extract the entire folder; run FileBridge.exe inside it.'
} else {
    Write-Host 'Distribute dist/FileBridge.exe (single-file mode; slower startup is expected).'
}
Write-Host 'Use the same build on both test computers. Do not distribute files from build/.'
