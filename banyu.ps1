$ErrorActionPreference = 'Stop'
$python = $env:BANYU_PYTHON
if (-not $python) {
    $local = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    $python = if (Test-Path -LiteralPath $local) { $local } else { (Get-Command python -CommandType Application).Source }
}
$entry = Join-Path $PSScriptRoot 'experiments\omp-base\banyu.py'
if ($MyInvocation.ExpectingInput) {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $input | & $python -I -B -X utf8 $entry @args
} else {
    & $python -I -B -X utf8 $entry @args
}
exit $LASTEXITCODE
