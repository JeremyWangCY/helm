$ErrorActionPreference = "Stop"
$python = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
$flags = @()
if ($python -eq "py") { $flags = @("-3") }
& $python @flags -c "import sys; sys.exit(sys.version_info < (3,10))"
if ($LASTEXITCODE) { throw "Python 3.10+ required" }
& $python @flags (Join-Path $PSScriptRoot "helm/cli.py") setup --offer-skills
exit $LASTEXITCODE
