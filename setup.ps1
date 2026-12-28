$ErrorActionPreference = "Stop"
$python = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
$flags = @()
if ($python -eq "py") { $flags = @("-3") }
& $python @flags -c "import sys; sys.exit(sys.version_info < (3,10))"
if ($LASTEXITCODE) { throw "Python 3.10+ required" }
$cli = Join-Path $PSScriptRoot "helm/cli.py"
& $python @flags $cli setup
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python @flags $cli skill install
exit $LASTEXITCODE
