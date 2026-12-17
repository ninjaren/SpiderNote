# 打包成單一 exe：在專案根目錄執行  .\build_exe.ps1
# 需要先安裝：pip install -r requirements.txt -r requirements-dev.txt
# 輸出：dist\WebCrawler.exe
#
# 說明：
# - --collect-submodules app.plugins：插件是執行時自動掃描載入的，PyInstaller 靜態分析看不到，必須明確收集
# - --collect-all playwright：把 Playwright 驅動程式一起打包（需要 pip install playwright）；
#   瀏覽器本身（Chromium）不在 exe 內，電腦上要另外裝過一次：python -m playwright install chromium
# - --windowed：不顯示黑色主控台視窗

$ErrorActionPreference = "Continue"  # PyInstaller 把進度寫到 stderr，不能當成錯誤；成敗改用結束碼判斷
Set-Location $PSScriptRoot

python -m PyInstaller `
    --noconfirm --clean `
    --onefile --windowed `
    --name WebCrawler `
    --collect-submodules app.plugins `
    --collect-all playwright `
    --exclude-module tests `
    main.py

if ($LASTEXITCODE -ne 0) { throw "打包失敗" }

# 自我檢查：執行剛打包好的 exe，確認插件與匯出都能運作
$out = Join-Path $env:TEMP "webcrawler_selftest.txt"
if (Test-Path $out) { Remove-Item $out }
$p = Start-Process -FilePath "dist\WebCrawler.exe" -ArgumentList "--selftest", $out -Wait -PassThru
if ($p.ExitCode -ne 0) {
    Get-Content $out -ErrorAction SilentlyContinue
    throw "exe 自我檢查失敗（結束碼 $($p.ExitCode)）"
}
Get-Content $out
Write-Host "完成：dist\WebCrawler.exe"
