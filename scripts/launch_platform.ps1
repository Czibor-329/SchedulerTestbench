# 启动或复用本机调度服务，并打开指定页面；不重复占用端口。
param([ValidateSet('workbench', 'research')][string]$Page = 'workbench')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot 'venv\Scripts\python.exe'
$baseUrl = 'http://127.0.0.1:8765'
if (-not (Test-Path -LiteralPath $python)) { throw "未找到 Python 环境：$python" }
function Test-WorkbenchService {
    try {
        $response = Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 2
        return ($null -ne $response.ok -and $response.ok -eq $true -and $response.service -eq 'ct-config-editor')
    } catch { return $false }
}
if (-not (Test-WorkbenchService)) {
    $listener = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    if ($listener) { throw '端口 8765 已被其他程序占用，无法启动调度服务。' }
    Start-Process -FilePath $python -ArgumentList '-m', 'app.backend.main' -WorkingDirectory $projectRoot -WindowStyle Hidden
    $ready = $false
    for ($attempt = 0; $attempt -lt 90; $attempt++) {
        Start-Sleep -Seconds 1
        if (Test-WorkbenchService) { $ready = $true; break }
    }
    if (-not $ready) { throw '调度服务启动超时，请在仓库目录运行 python -m app.backend.main 查看错误。' }
}
$path = if ($Page -eq 'research') { '/capacity_research.html' } else { '/config_editor.html' }
Start-Process "$baseUrl$path"
