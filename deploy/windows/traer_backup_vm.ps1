# traer_backup_vm.ps1 - trae la ultima copia completa de la VM a una carpeta de OneDrive (que la sube sola).
#
# Que hace, en orden:
#   1. Pregunta a la VM cual es la copia mas nueva (liq-completo-AAAAMMDD.tar.zst en ~/backups-completos). Si ya esta en OneDrive, no hace nada.
#   2. La baja con scp a una carpeta LOCAL de trabajo (no a OneDrive: asi OneDrive no intenta subir un archivo a medio bajar).
#   3. Compara su SHA-256 con el que calculo la VM. Si no coincide, la borra y avisa en el log: NUNCA llega a OneDrive una copia dudosa.
#   4. La mueve a OneDrive\Backups-LIQ (mismo disco: es un renombrado, instantaneo) y recien ahi borra las copias viejas, dejando las ultimas 2.
#
# Es idempotente: se puede correr todas las veces que se quiera. Solo LEE de la VM; no escribe ni borra nada alla.
# Log: %LOCALAPPDATA%\liq-backup\traer_backup.log   (no avisa por Telegram ni por ningun otro medio).
# Sin caracteres fuera de ASCII a proposito: PowerShell 5.1 los lee mal si el archivo no tiene BOM.

param(
    [string]$Vm = 'ubuntu@openclaw-vm2',
    [string]$RemotoDir = '~/backups-completos',
    [string]$Destino = '',
    [int]$Guardar = 2,
    [int]$MinimoLibreGB = 6
)

$ErrorActionPreference = 'Stop'
$base = Join-Path $env:LOCALAPPDATA 'liq-backup'
$staging = Join-Path $base 'staging'
$log = Join-Path $base 'traer_backup.log'
New-Item -ItemType Directory -Force -Path $staging | Out-Null

function Log([string]$m) {
    $linea = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m
    Add-Content -Path $log -Value $linea
    Write-Output $linea
}

function Remoto([string]$comando) {
    $salida = & ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 $Vm $comando
    if ($LASTEXITCODE -ne 0) { throw "ssh fallo (codigo $LASTEXITCODE) con: $comando" }
    return ($salida | Out-String).Trim()
}

try {
    if ((Test-Path $log) -and ((Get-Item $log).Length -gt 200KB)) {
        Get-Content $log -Tail 200 | Set-Content ($log + '.tmp'); Move-Item -Force ($log + '.tmp') $log
    }

    if (-not $Destino) {
        if (-not $env:OneDrive) { throw 'OneDrive no esta configurado (la variable OneDrive esta vacia)' }
        $Destino = Join-Path $env:OneDrive 'Backups-LIQ'
    }
    New-Item -ItemType Directory -Force -Path $Destino | Out-Null

    $libre = [math]::Round((Get-PSDrive -Name ((Split-Path $staging -Qualifier).TrimEnd(':'))).Free / 1GB, 1)
    if ($libre -lt $MinimoLibreGB) { throw "quedan $libre GB libres en el disco: hacen falta $MinimoLibreGB" }

    $remoto = Remoto "ls -1t $RemotoDir/liq-completo-*.tar.zst 2>/dev/null | head -1"
    if (-not $remoto) { Log 'la VM no tiene copias completas todavia'; exit 0 }
    $nombre = Split-Path $remoto -Leaf

    if (Test-Path (Join-Path $Destino $nombre)) { Log "ya esta en OneDrive: $nombre"; exit 0 }

    $shaRemoto = (Remoto "cut -d' ' -f1 $remoto.sha256").ToLower()
    if ($shaRemoto -notmatch '^[0-9a-f]{64}$') { throw "la VM no dio un SHA-256 valido para $nombre" }

    $parte = Join-Path $staging ($nombre + '.parte')
    Remove-Item -Force -ErrorAction SilentlyContinue $parte
    Log "bajando $nombre"
    Push-Location $staging
    try {
        & scp -q -o BatchMode=yes -o ServerAliveInterval=30 ($Vm + ':' + $remoto) ('.\' + $nombre + '.parte')
        if ($LASTEXITCODE -ne 0) { throw "scp fallo (codigo $LASTEXITCODE)" }
    } finally { Pop-Location }

    $shaLocal = (Get-FileHash -Algorithm SHA256 -Path $parte).Hash.ToLower()
    if ($shaLocal -ne $shaRemoto) {
        Remove-Item -Force $parte
        throw "el SHA-256 no coincide (VM $($shaRemoto.Substring(0,12))..., local $($shaLocal.Substring(0,12))...): se borro la descarga y NO se copio a OneDrive"
    }

    $final = Join-Path $staging $nombre
    Move-Item -Force $parte $final
    Move-Item -Force $final (Join-Path $Destino $nombre)
    Set-Content -Path (Join-Path $Destino ($nombre + '.sha256')) -Value ($shaLocal + '  ' + $nombre) -Encoding ascii
    $mb = [math]::Round((Get-Item (Join-Path $Destino $nombre)).Length / 1MB)
    Log "ok: $nombre ($mb MB) verificado y copiado a $Destino"

    # La rotacion va DESPUES de una copia buena y verificada: un dia fallido no vacia la carpeta.
    Get-ChildItem -Path $Destino -Filter 'liq-completo-*.tar.zst' | Sort-Object Name -Descending | Select-Object -Skip $Guardar | ForEach-Object {
        Remove-Item -Force $_.FullName
        Remove-Item -Force -ErrorAction SilentlyContinue ($_.FullName + '.sha256')
        Log "borrada la copia vieja $($_.Name)"
    }
    exit 0
} catch {
    Log ('ERROR: ' + $_.Exception.Message)
    exit 1
}
