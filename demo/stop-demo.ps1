#requires -Version 5.1
# 停止演示服务；默认保留数据库容器，便于下次秒开。

param([switch]$StopDatabase, [switch]$NoPause)

$ErrorActionPreference = 'Stop'
$demo = Split-Path -Parent $MyInvocation.MyCommand.Path
$runtimePath = Join-Path $demo '.runtime.json'

function Say($text, $color = 'Gray') { Write-Host $text -ForegroundColor $color }
function Pause-IfInteractive {
    if (-not $NoPause -and -not $env:DEMO_NO_PAUSE) { Read-Host '按回车关闭' }
}
function Invoke-Native([string]$file, [string[]]$arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $file @arguments 2>$null
        return @{ Output = $output; Code = $LASTEXITCODE }
    } finally {
        $ErrorActionPreference = $previous
    }
}

if (-not (Test-Path $runtimePath)) {
    Write-Host '未找到 demo\.runtime.json' -ForegroundColor Red
    Pause-IfInteractive
    exit 1
}
$runtime = Get-Content $runtimePath -Raw | ConvertFrom-Json

$expected = [ordered]@{
    'mcp'         = 'datainsight.integrations.mcp'
    'a2a'         = 'datainsight.integrations.a2a'
    'a2a_product' = 'datainsight.integrations.a2a'
    'a2a_refund'  = 'datainsight.integrations.a2a'
    'api'         = 'datainsight.main:app'
    'web'         = 'vite.js'
}

Write-Host ''
Say '停止演示服务 ...' Cyan
foreach ($name in $expected.Keys) {
    $record = $runtime.processes.$name
    if (-not $record) { continue }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($record.pid)" -ErrorAction SilentlyContinue
    if (-not $process) {
        Say ("  {0,-12} 已停止" -f $name) DarkGray
        continue
    }
    if ($process.CommandLine -notlike "*$($expected[$name])*") {
        Say ("  {0,-12} PID {1} 与预期命令不匹配，已跳过（不误杀其它进程）" -f $name, $record.pid) Yellow
        continue
    }
    Stop-Process -Id $record.pid -Force -ErrorAction SilentlyContinue
    Say ("  {0,-12} 已停止 (PID {1})" -f $name, $record.pid) Green
}

if ($StopDatabase) {
    $inspect = Invoke-Native 'docker' @('inspect', $runtime.container)
    if ($inspect.Code -eq 0) {
        $info = $inspect.Output | ConvertFrom-Json
        if ($info[0].Config.Labels.'datainsight.demo.owner' -eq $runtime.owner) {
            Invoke-Native 'docker' @('stop', $runtime.container) | Out-Null
            Say '  演示数据库已停止' Green
        } else {
            Say '  容器归属校验未通过，未操作数据库' Yellow
        }
    } else {
        Say '  未找到演示容器，跳过数据库停止' DarkGray
    }
} else {
    Say '  演示数据库保持运行（如需停止：停止演示.bat -StopDatabase）' DarkGray
}
Write-Host ''
Pause-IfInteractive
