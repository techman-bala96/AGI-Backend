# Apply database migrations (fixes 503 "Database schema not applied" and empty event types)
# Run from repo root: .\backend\scripts\run_migrations.ps1
# Or from backend: .\scripts\run_migrations.ps1

$BackendDir = Join-Path (Split-Path $PSScriptRoot -Parent) ""
if (-not (Test-Path (Join-Path $BackendDir "alembic.ini"))) {
    Write-Host "Run this script from repo root or from backend folder." -ForegroundColor Red
    exit 1
}
Set-Location $BackendDir
Write-Host "Running: alembic upgrade head (from $BackendDir)" -ForegroundColor Cyan
alembic upgrade head
if ($LASTEXITCODE -eq 0) {
    Write-Host "Done. Restart the API server if it is running." -ForegroundColor Green
} else {
    Write-Host "Migration failed. Check that PostgreSQL is running and .env DATABASE_URL is correct." -ForegroundColor Red
    exit 1
}
