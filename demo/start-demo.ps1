#requires -Version 5.1
# 一键启动 A2A 多 Agent 数据分析演示（Windows）
# 只启动本项目自带的演示容器与服务，不会操作其它容器、端口或数据。

param([switch]$NoPause, [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$demo = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $demo
$runtimePath = Join-Path $demo '.runtime.json'

function Say($text, $color = 'Gray') { Write-Host $text -ForegroundColor $color }
function Pause-IfInteractive {
    if (-not $NoPause -and -not $env:DEMO_NO_PAUSE) { Read-Host '按回车关闭' }
}
function Fail($text) {
    Write-Host ''
    Write-Host "[失败] $text" -ForegroundColor Red
    Write-Host "日志目录：$demo\logs" -ForegroundColor DarkGray
    Write-Host ''
    Pause-IfInteractive
    exit 1
}
function Test-PortOpen([int]$port, [int]$timeoutMs = 800) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync('127.0.0.1', $port)
        return ($task.Wait($timeoutMs) -and $client.Connected)
    } catch { return $false } finally { $client.Dispose() }
}
function Wait-Port([int]$port, [int]$seconds) {
    for ($i = 0; $i -lt $seconds; $i++) {
        if (Test-PortOpen $port 500) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}
function Invoke-Native([string]$file, [string[]]$arguments) {
    # 原生命令的 stderr 不应在 ErrorActionPreference=Stop 下中断脚本。
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $file @arguments 2>$null
        return @{ Output = $output; Code = $LASTEXITCODE }
    } finally {
        $ErrorActionPreference = $previous
    }
}

Write-Host ''
Write-Host '  A2A 多 Agent 数据分析演示 · 一键启动' -ForegroundColor Cyan
Write-Host '  ------------------------------------' -ForegroundColor DarkGray

if (-not (Test-Path $runtimePath)) {
    Fail '缺少 demo\.runtime.json。首次使用请先执行：backend\.venv\Scripts\python.exe -B demo\run.py up'
}
$runtime = Get-Content $runtimePath -Raw | ConvertFrom-Json
$container = $runtime.container
$mysqlPort = [int]$runtime.mysql_port

Write-Host '[1/6] 检查 Docker ...' -ForegroundColor Gray
$dockerInfo = Invoke-Native 'docker' @('info', '--format', '{{.ServerVersion}}')
if ($dockerInfo.Code -ne 0) {
    Say '      Docker 未运行，尝试启动 Docker Desktop ...' Yellow
    $candidates = @(
        (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Docker\Docker\Docker Desktop.exe')
    ) | Where-Object { $_ -and (Test-Path $_) }
    if (-not $candidates) { Fail '找不到 Docker Desktop，请手动启动后重试。' }
    Start-Process $candidates[0] | Out-Null
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 2
        if ((Invoke-Native 'docker' @('info', '--format', '{{.ServerVersion}}')).Code -eq 0) {
            $ready = $true
            break
        }
    }
    if (-not $ready) { Fail 'Docker 在 2 分钟内未就绪。请等 Docker Desktop 显示 Running 后重试。' }
}
Say '      Docker 已就绪' Green

Write-Host '[2/6] 启动演示数据库 ...' -ForegroundColor Gray
$inspect = Invoke-Native 'docker' @('inspect', $container)
if ($inspect.Code -ne 0) {
    Fail "容器 $container 不存在。请先执行 python demo\run.py up 初始化演示环境。"
}
$info = $inspect.Output | ConvertFrom-Json
$label = $info[0].Config.Labels.'datainsight.demo.owner'
if (-not $label) { Fail '容器标签缺失，无法确认归属，已停止操作。' }
if ($label -ne $runtime.owner) { Fail '容器归属标签不匹配，已停止操作（不会动非本项目容器）。' }

if ($info[0].State.Running -ne $true) {
    $started = Invoke-Native 'docker' @('start', $container)
    if ($started.Code -ne 0) { Fail "无法启动容器 $container。" }
    Say '      容器已启动' Green
} else {
    Say '      容器已在运行' Green
}
if (-not (Wait-Port $mysqlPort 30)) {
    Fail "数据库端口 $mysqlPort 未就绪，请查看容器日志：docker logs $container"
}
Say "      数据库端口 $mysqlPort 已就绪" Green

Write-Host '[3/6] 检查运行依赖 ...' -ForegroundColor Gray
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Fail "缺少后端虚拟环境：$python" }
if (-not (Test-Path (Join-Path $root 'frontend\node_modules'))) {
    Fail '缺少前端依赖 frontend\node_modules，请先在该目录执行 npm install。'
}
if (-not (Test-Path (Join-Path $root 'frontend\node_modules\vite\bin\vite.js'))) {
    Fail '前端依赖不完整（缺少 vite），请重新 npm install。'
}
Say '      依赖完整' Green

Write-Host '[4/6] 检查模型配置 ...' -ForegroundColor Gray
$modelName = if ($runtime.model) { $runtime.model } elseif ($env:OPENAI_MODEL) { $env:OPENAI_MODEL } else { '（未指定）' }
if ($env:OPENAI_API_KEY) {
    Say "      已检测到模型密钥，使用模型：$modelName" Green
} else {
    Say '      未检测到 OPENAI_API_KEY：演示仍可运行，但分析会走规则降级（没有模型结论）。' Yellow
    Say '      如需模型能力，请先设置 OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL。' DarkGray
}

Write-Host '[5/6] 启动后端、Agent 与前端 ...' -ForegroundColor Gray
& $python -B (Join-Path $demo 'run.py') 'start'
if ($LASTEXITCODE -ne 0) { Fail '服务启动脚本返回失败，请查看上面的提示与 demo\logs。' }

Write-Host '[6/6] 等待服务就绪 ...' -ForegroundColor Gray
$checks = @(
    @{ Name = 'MCP 查询服务'; Port = 8765 },
    @{ Name = '销售 Agent'; Port = 8766 },
    @{ Name = '产品 Agent'; Port = 8767 },
    @{ Name = '退款 Agent'; Port = 8768 },
    @{ Name = '平台 API'; Port = 18000 },
    @{ Name = '前端工作台'; Port = 5175 }
)
$allReady = $true
foreach ($check in $checks) {
    if (Wait-Port $check.Port 60) {
        Say ("      {0,-8} :{1} 就绪" -f $check.Name, $check.Port) Green
    } else {
        Say ("      {0,-8} :{1} 未就绪" -f $check.Name, $check.Port) Red
        $allReady = $false
    }
}
if (-not $allReady) { Fail '有服务未就绪，请查看 demo\logs 下对应日志。' }

if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:5175' }
Write-Host ''
Write-Host '  演示已就绪： http://127.0.0.1:5175' -ForegroundColor Green
Write-Host '  登录账号保存在 demo\.runtime.json（脚本不显示密码）' -ForegroundColor DarkGray
Write-Host '  示例问题：最近半年哪个产品值得加推？退款金额率是多少？' -ForegroundColor DarkGray
Write-Host '  追问示例：那退款呢 / 把刚才那个表按渠道拆开' -ForegroundColor DarkGray
Write-Host ''
Write-Host '  请保持本窗口开启（可最小化），关闭窗口会停止演示；停止请运行「停止演示.bat」' -ForegroundColor DarkGray
Write-Host ''
Pause-IfInteractive
