# สร้างชุดติดตั้งสำหรับส่งมอบ/อัปเดตร้าน
#   powershell -ExecutionPolicy Bypass -File tools\build_release.ps1 -Notes "แก้ปัญหา…"
#
# ขั้นตอน: test → สร้าง assets → PyInstaller (build\release ไม่แตะ dist\ ที่ใช้งานอยู่) → --selfcheck
#          → Inno Setup (ถ้าติดตั้งไว้) → latest.json สำหรับโฟลเดอร์อัปเดตในร้าน
param(
    [string]$Notes = "",
    [switch]$Force,          # บังคับทุกเครื่องอัปเดต (latest.json force=true)
    [switch]$SkipTests
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"

$version = (& $py -c "from app.constants import APP_VERSION; print(APP_VERSION)").Trim()
Write-Host "== Coffee POS $version ==" -ForegroundColor Cyan

if (-not $SkipTests) {
    & $py -m pytest -q tests
    if ($LASTEXITCODE -ne 0) { throw "tests failed — ยกเลิกการ build" }
}

& $py tools\make_assets.py
& (Join-Path $root ".venv\Scripts\pyinstaller.exe") build\coffee-pos.spec --noconfirm --clean `
    --distpath build\release --workpath build\work
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$exe = Join-Path $root "build\release\coffee-pos\coffee-pos.exe"
$p = Start-Process $exe -ArgumentList "--selfcheck" -PassThru -Wait
Get-Content (Join-Path $root "build\release\coffee-pos\logs\selfcheck.txt") -Encoding UTF8 | Select-Object -Last 1
if ($p.ExitCode -ne 0) { throw "selfcheck failed — ดู build\release\coffee-pos\logs\selfcheck.txt" }
Remove-Item (Join-Path $root "build\release\coffee-pos\logs") -Recurse -Force -ErrorAction SilentlyContinue

$iscc = @("C:\Program Files (x86)\Inno Setup 6\ISCC.exe", "C:\Program Files\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
New-Item -ItemType Directory -Force (Join-Path $root "dist\installer") | Out-Null
if ($iscc) {
    & $iscc "/DAppVersion=$version" "/DSourceDir=$root\build\release\coffee-pos" build\installer.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
    $installer = "CoffeePOS-Setup-$version.exe"
} else {
    Write-Warning "ไม่พบ Inno Setup 6 — ข้ามการสร้างตัวติดตั้ง (ติดตั้งจาก https://jrsoftware.org/isdl.php)"
    $installer = ""
}

if ($installer) {
    $sha = (Get-FileHash -Algorithm SHA256 (Join-Path $root "dist\installer\$installer")).Hash.ToLower()
    $latest = [ordered]@{ version = $version; installer = $installer; sha256 = $sha; notes = $Notes; force = [bool]$Force }
    $latest | ConvertTo-Json | Out-File -Encoding utf8 (Join-Path $root "dist\installer\latest.json")
    Write-Host "เสร็จ: dist\installer\$installer + latest.json" -ForegroundColor Green
    Write-Host "อัปเดตร้าน: คัดลอกทั้งสองไฟล์ไปโฟลเดอร์อัปเดตที่แชร์ในร้าน (เก็บตัวติดตั้งเวอร์ชันเก่าไว้เผื่อย้อนกลับ)"
} else {
    Write-Host "เสร็จ (ไม่มีตัวติดตั้ง): build\release\coffee-pos" -ForegroundColor Yellow
}
