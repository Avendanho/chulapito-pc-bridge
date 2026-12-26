$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$TokenPath = Join-Path $RepoRoot "token.txt"
if (-not (Test-Path $TokenPath)) {
    throw "token.txt nao encontrado em $RepoRoot. Inicie bridge\server.py uma vez para gerar o token local."
}

$token = (Get-Content $TokenPath -Raw).Trim()
$headers = @{ "X-Chulapito-Token" = $token }

Write-Host "1) Testando GET /health ..."
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8765/health"

Write-Host "2) Testando GET /commands (com token) ..."
$cmds = Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8765/commands" -Headers $headers
Write-Host ("Comandos disponiveis: " + $cmds.commands.Count)

Write-Host "3) Testando POST /command (status) ..."
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/command" -Headers $headers -ContentType "application/json" -Body '{"command":"status"}'
