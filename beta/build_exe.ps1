param(
    [switch]$Clean
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if ($Clean) {
    Remove-Item -Recurse -Force "$Root\build" -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force "$Root\dist" -ErrorAction SilentlyContinue
}

python -m pip install pyinstaller

python -m PyInstaller `
  --noconfirm `
  --clean `
  --windowed `
  --onedir `
  --uac-admin `
  --name RockWorldBattleNotifier `
  --add-data "config;config" `
  --add-data "samples;samples" `
  app.py

$ZipPath = "$Root\RockWorldBattleNotifier_dist.zip"
if (Test-Path $ZipPath) {
    Remove-Item $ZipPath -Force
}

tar.exe -a -c -f $ZipPath -C "$Root\dist" RockWorldBattleNotifier

Write-Host ""
Write-Host "打包完成：$Root\dist\RockWorldBattleNotifier"
Write-Host "压缩包：$ZipPath"
