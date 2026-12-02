<# Mantiene el broker local y el consumidor de la oficina piloto en marcha.
   Ejecutar con el usuario Windows que protege la credencial del consumidor. #>
param([int]$IntervaloSegundos = 5)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$base = Join-Path $env:LOCALAPPDATA 'IIC-Smart-Office\broker-private'
$config = Join-Path $base 'mosquitto.conf'
$brokerExe = Join-Path $env:ProgramFiles 'mosquitto\mosquitto.exe'
$consumidor = Join-Path $PSScriptRoot 'consumidor_smart_office.ps1'
$logs = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Path $logs -Force | Out-Null

function Registrar([string]$Mensaje) {
    $linea = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Mensaje
    Add-Content -LiteralPath (Join-Path $logs 'supervisor.log') -Value $linea -Encoding UTF8
}

function PuertoBrokerDisponible {
    $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    return [bool]($listeners | Where-Object { $_.Port -eq 8883 -and $_.Address.ToString() -eq '127.0.0.1' })
}

function ArchivoLog([string]$Nombre, [string]$Flujo) {
    return Join-Path $logs ('{0}.{1}.log' -f $Nombre, $Flujo)
}

function HayConsumidor {
    $candado = New-Object System.Threading.Mutex($false, 'Local\IICSmartOfficeConsumer')
    $libre = $false
    try {
        try { $libre = $candado.WaitOne(0) }
        catch [System.Threading.AbandonedMutexException] { $libre = $true }
        return -not $libre
    } finally {
        if ($libre) { $candado.ReleaseMutex() }
        $candado.Dispose()
    }
}

$mutex = New-Object System.Threading.Mutex($false, 'Local\IICSmartOfficeSupervisor')
$adquirido = $false
try {
    try { $adquirido = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $adquirido = $true }
    if (-not $adquirido) { exit 0 }
    foreach ($ruta in @($brokerExe, $config, $consumidor)) {
        if (-not (Test-Path -LiteralPath $ruta -PathType Leaf)) { throw "Falta un archivo requerido: $ruta" }
    }
    Registrar 'Supervisor iniciado.'
    $broker = $null
    $receptor = $null
    $proximoBroker = [DateTime]::MinValue
    $proximoReceptor = [DateTime]::MinValue
    $inicioReceptor = [DateTime]::MinValue
    $esperaBroker = 5
    $esperaReceptor = 5
    while ($true) {
        try {
            $ahora = Get-Date
            if (PuertoBrokerDisponible) {
                $esperaBroker = 5
            } else {
                if (($null -eq $broker -or $broker.HasExited) -and $ahora -ge $proximoBroker) {
                    $broker = Start-Process -FilePath $brokerExe -ArgumentList @('-c', ('"{0}"' -f $config)) `
                        -WorkingDirectory (Split-Path $brokerExe) -WindowStyle Hidden -PassThru `
                        -RedirectStandardOutput (ArchivoLog 'broker' 'salida') `
                        -RedirectStandardError (ArchivoLog 'broker' 'error')
                    Registrar "Broker iniciado (PID $($broker.Id))."
                    $proximoBroker = $ahora.AddSeconds($esperaBroker)
                    $esperaBroker = [Math]::Min($esperaBroker * 2, 60)
                }
            }
            if ($null -ne $receptor -and $receptor.HasExited) {
                if (($ahora - $inicioReceptor).TotalSeconds -ge 60) { $esperaReceptor = 5 }
                else { $esperaReceptor = [Math]::Min($esperaReceptor * 2, 60) }
                $proximoReceptor = $ahora.AddSeconds($esperaReceptor)
                Registrar "Consumidor terminado; se reintentará en $esperaReceptor segundos."
                $receptor = $null
            }
            if ($null -eq $receptor -and $ahora -ge $proximoReceptor -and -not (HayConsumidor)) {
                $receptor = Start-Process -FilePath 'powershell.exe' `
                    -ArgumentList @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $consumidor), '-Activar') `
                    -WorkingDirectory $project -WindowStyle Hidden -PassThru `
                    -RedirectStandardOutput (ArchivoLog 'consumidor' 'salida') `
                    -RedirectStandardError (ArchivoLog 'consumidor' 'error')
                $inicioReceptor = $ahora
                Registrar "Consumidor iniciado (PID $($receptor.Id))."
            }
        } catch {
            Registrar "No se pudo iniciar o supervisar Smart Office: $($_.Exception.Message)"
        }
        Start-Sleep -Seconds $IntervaloSegundos
    }
} finally {
    if ($adquirido) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
