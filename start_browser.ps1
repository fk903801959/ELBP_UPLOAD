# 打开一个"可被自动化接管"的浏览器窗口（优先使用系统默认浏览器）
# 首次使用需在其中登录单一窗口；云端质检台走接口，不需要打开网页。
$ErrorActionPreference = "Continue"
$port = 9222
$profileRoot = Join-Path $PSScriptRoot "browser-profiles"
$customsUrl = "https://swapp.singlewindow.cn/deskserver/sw/deskIndex?menu_id=dec001"

# 1) 读注册表，判断系统默认浏览器
$progId = ""
try {
    $progId = (Get-ItemProperty "HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice" -ErrorAction Stop).ProgId
} catch { }

$preferred = @()
if ($progId -match "Edge") {
    $preferred = @(
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
    )
} elseif ($progId -match "Chrome") {
    $preferred = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
    )
} elseif ($progId -match "Brave") {
    $preferred = @(
        "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
        "${env:ProgramFiles(x86)}\BraveSoftware\Brave-Browser\Application\brave.exe"
    )
}

# 2) 兜底候选：Chrome → Edge
$fallback = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
)

$exe = ($preferred + $fallback) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $exe) {
    Write-Host ""
    Write-Host "× 没有找到 Chrome / Edge，请先安装其中一个。" -ForegroundColor Red
    Write-Host ""
    Read-Host "按回车退出"
    exit 1
}

# 3) 按浏览器分目录存配置，避免 Chrome/Edge 互相影响
$kind = "chrome"
if ($exe -match "msedge") { $kind = "edge" }
elseif ($exe -match "brave") { $kind = "brave" }
$profileDir = Join-Path $profileRoot $kind

New-Item -ItemType Directory -Force -Path $profileDir | Out-Null

$chromeArgs = @(
    "--remote-debugging-port=$port",
    "--user-data-dir=`"$profileDir`"",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-popup-blocking",
    "--start-maximized",
    $customsUrl
)

Write-Host ""
Write-Host "默认浏览器： $progId"
Write-Host "启动程序：   $exe" -ForegroundColor Cyan
Write-Host "调试端口：   $port"
Write-Host "独立配置：   $profileDir"
Write-Host ""
Write-Host "这个窗口是专用的：以后每次都用它，登录状态会保留。" -ForegroundColor Yellow
Write-Host "请在其中完成单一窗口登录（插电子口岸卡 / 输入口令）。"
Write-Host "云端质检台不需要打开：校验和图片都走接口。"
Write-Host ""

Start-Process -FilePath $exe -ArgumentList $chromeArgs

Start-Sleep -Seconds 3
try {
    $info = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -TimeoutSec 5
    Write-Host "√ 调试端口已就绪：$($info.Browser)" -ForegroundColor Green
} catch {
    Write-Host "× 调试端口还没起来，请等几秒后重试，或检查是否有安全软件拦截。" -ForegroundColor Red
}

Write-Host ""
Write-Host "下一步：双击 run.bat 或 exe 启动工具界面。" -ForegroundColor Cyan
Write-Host ""
