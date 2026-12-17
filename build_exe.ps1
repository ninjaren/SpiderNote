# 打包成「資料夾式」Windows 程式並壓成 zip：在專案根目錄執行  .\build_exe.ps1
# 需要先安裝：pip install -r requirements.txt -r requirements-dev.txt playwright
# 輸出：dist\WebCrawler\WebCrawler.exe（整個資料夾）與 dist\SpiderNote-<版本>-win64.zip
#
# 說明：
# - 用資料夾式（--onedir）而不是單一 exe：PySide6/Qt 是 LGPL 授權，使用者有權替換其函式庫，
#   資料夾式讓這些函式庫以獨立檔案存在，才符合授權要求；啟動速度也比單一 exe 快
# - --collect-submodules app.plugins：插件是執行時自動掃描載入的，PyInstaller 靜態分析看不到，必須明確收集
# - --collect-all playwright：把 Playwright 驅動程式一起打包；
#   瀏覽器本身（Chromium）不在包內，使用者在「設定」按「下載動態網頁瀏覽器」即可
# - --windowed：不顯示黑色主控台視窗
# - 授權檔（LICENSE、THIRD_PARTY_LICENSES.txt）會放在 exe 旁邊，一起進 zip

param([string]$Version = "v0.1.0")

$ErrorActionPreference = "Continue"  # PyInstaller 把進度寫到 stderr，不能當成錯誤；成敗改用結束碼判斷
Set-Location $PSScriptRoot

python -m PyInstaller `
    --noconfirm --clean `
    --onedir --windowed `
    --name WebCrawler `
    --collect-submodules app.plugins `
    --collect-all playwright `
    --exclude-module tests `
    main.py

if ($LASTEXITCODE -ne 0) { throw "打包失敗" }

# 授權檔放到 exe 旁邊
Copy-Item LICENSE, THIRD_PARTY_LICENSES.txt "dist\WebCrawler\" -Force

# 自我檢查：執行剛打包好的 exe，確認插件與匯出都能運作
$out = Join-Path $env:TEMP "webcrawler_selftest.txt"
if (Test-Path $out) { Remove-Item $out }
$p = Start-Process -FilePath "dist\WebCrawler\WebCrawler.exe" -ArgumentList "--selftest", $out -Wait -PassThru
if ($p.ExitCode -ne 0) {
    Get-Content $out -ErrorAction SilentlyContinue
    throw "exe 自我檢查失敗（結束碼 $($p.ExitCode)）"
}
Get-Content $out

# 壓成 zip（資料夾名稱放在 zip 最上層，解壓縮後是一個乾淨的資料夾）
$zip = "dist\SpiderNote-$Version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "dist\WebCrawler" -DestinationPath $zip
$mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "完成：$zip（$mb MB）"
