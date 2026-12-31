$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Install the project dependencies as described in README.md.' }
foreach ($module in @('src.warehouse', 'src.analytics', 'src.model', 'src.powerbi', 'src.dashboard', 'src.preview')) {
    & $python -m $module
    if ($LASTEXITCODE) { throw "$module failed" }
}
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE) { throw 'Quality checks failed' }
