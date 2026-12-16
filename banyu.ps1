$ErrorActionPreference = 'Stop'
$python = $env:BANYU_PYTHON
if (-not $python) {
    $local = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    $python = if (Test-Path -LiteralPath $local) { $local } else { (Get-Command python -CommandType Application).Source }
}
& $python -I -B -X utf8 (Join-Path $PSScriptRoot 'experiments\omp-base\banyu.py') @args
exit $LASTEXITCODE
