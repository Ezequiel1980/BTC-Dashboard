# registrar_tarea_backup.ps1 - crea (o reemplaza) la tarea programada de Windows que corre traer_backup_vm.ps1.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\registrar_tarea_backup.ps1            # registra
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\windows\registrar_tarea_backup.ps1 -Quitar    # la borra
#
# Corre todos los domingos a las 11:00 con el usuario actual y SOLO con la sesion iniciada (no guarda ninguna contrasena).
# -StartWhenAvailable: si el PC estaba apagado a esa hora, corre apenas se enciende. El script es idempotente: si no hay una copia
# nueva en la VM, no hace nada. La VM genera una copia por mes, asi que la mayoria de las semanas el resultado es "ya esta".
# No cambia la politica de ejecucion de scripts del sistema: el -ExecutionPolicy Bypass vale solo para esa invocacion.

param([switch]$Quitar)

$ErrorActionPreference = 'Stop'
$nombre = 'LIQ - Traer copia completa de la VM'

if ($Quitar) {
    Unregister-ScheduledTask -TaskName $nombre -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "tarea '$nombre' borrada (si existia)"
    exit 0
}

$script = Join-Path $PSScriptRoot 'traer_backup_vm.ps1'
if (-not (Test-Path $script)) { throw "no encuentro $script" }

$accion = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $script)
$disparador = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '11:00'
$config = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger $disparador -Settings $config -Principal $principal -Force `
    -Description 'Trae la ultima copia completa de la VM (liq-completo-*.tar.zst) a OneDrive\Backups-LIQ, verificando el SHA-256.' | Out-Null
Get-ScheduledTask -TaskName $nombre | Select-Object TaskName, State | Format-Table -AutoSize | Out-String | Write-Output
