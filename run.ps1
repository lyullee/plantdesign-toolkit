$ErrorActionPreference = 'Stop'
$taskPython = $env:PLANTDESIGN_PYTHON
if (-not $taskPython) {
    $bundledPython = Join-Path -Path $env:USERPROFILE -ChildPath '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $bundledPython) {
        $taskPython = $bundledPython
    } else {
        $pythonCommand = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $pythonCommand) { throw 'Python 3.11 이상을 설치하거나 PLANTDESIGN_PYTHON에 실행 파일 경로를 지정하세요.' }
        $taskPython = $pythonCommand.Source
    }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    & $taskPython -m plantdesign @args
    $taskExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $taskExitCode
