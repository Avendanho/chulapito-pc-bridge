$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ConfigPath = Join-Path $RepoRoot "config.json"
if (-not (Test-Path $ConfigPath)) {
    throw "config.json nao encontrado em $RepoRoot. Copie config.example.json para config.json antes de instalar a inicializacao."
}

$candidates = @(
    (Join-Path $RepoRoot ".venv\Scripts\python.exe")
)
foreach ($cmdName in @("python.exe", "py.exe", "python3.exe")) {
    $found = Get-Command $cmdName -All -ErrorAction SilentlyContinue
    foreach ($item in $found) {
        if ($item.Source -and ($item.Source -notlike "*\Microsoft\WindowsApps\*")) {
            $candidates += $item.Source
        }
    }
}

$python = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $python) {
    throw "Nenhum executavel funcional do Python foi encontrado (.venv, python.exe ou py.exe)."
}

$script = Join-Path $RepoRoot "bridge\server.py"
$currentUser = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $python -Argument "`"$script`"" -WorkingDirectory $RepoRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "Chulapito PC Bridge" -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description "Ponte local de comandos do Chulapito PC Bridge" -Force
Write-Host "Tarefa 'Chulapito PC Bridge' criada para iniciar no logon de $currentUser usando $python."
