param([int]$Port = 8765, [string]$Database = '')
$ErrorActionPreference = 'Stop'
$apiArguments = @()
if ($Database) { $apiArguments += @('--db', $Database) }
$apiArguments += @('serve', '--host', '127.0.0.1', '--port', "$Port")
Write-Host "공장설계 API: http://127.0.0.1:$Port/health"
Write-Host '서버 종료: Ctrl+C'
& (Join-Path $PSScriptRoot 'run.ps1') @apiArguments
