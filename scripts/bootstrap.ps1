$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ (or use Python 3.12+ and pip).'
    }
    & uv sync --python 3.12 --extra dev @args
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed: $LASTEXITCODE" }
} finally { Pop-Location }
