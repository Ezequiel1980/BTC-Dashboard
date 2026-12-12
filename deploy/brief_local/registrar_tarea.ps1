# Registra la tarea programada "BriefMatutino" (solo para el usuario actual, solo con sesión iniciada: usa su login de Claude y sus claves ssh).
# Tres intentos por día (el brief se genera ~08:40 ART): si el primero ya importó, los otros no llaman a Claude.
$py = (Get-Command pythonw.exe).Source
$script = Join-Path $PSScriptRoot 'brief_local.py'
$accion = New-ScheduledTaskAction -Execute $py -Argument "`"$script`"" -WorkingDirectory $PSScriptRoot
$disparos = @('09:10','10:30','12:30') | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName 'BriefMatutino' -Action $accion -Trigger $disparos -Settings $ajustes -Description 'Importa el brief matinal del artefacto de Claude web a la plataforma (deploy/brief_local)' -Force | Out-Null
Get-ScheduledTask -TaskName 'BriefMatutino' | Select-Object TaskName, State | Format-Table -AutoSize
