$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    if (-not (Get-Command "uv" -ErrorAction SilentlyContinue)) {
        throw "uv is required. Install it and add it to PATH."
    }
    & uv run --project agent python scripts/run_experiment.py @args
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $exitCode
