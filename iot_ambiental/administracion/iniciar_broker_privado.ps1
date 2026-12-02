<# Ejecutar únicamente en PowerShell elevado, después de revisar el plan de activación.
   No instala ni inicia el consumidor Django. #>
$ErrorActionPreference = 'Stop'
$base = 'C:\Users\HP\AppData\Local\IIC-Smart-Office\broker-private'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Se requiere PowerShell como administrador.'
}
if ([Environment]::GetEnvironmentVariable('MOSQUITTO_DIR', 'Machine') -ne $base) {
    throw 'MOSQUITTO_DIR de máquina no apunta a la configuración privada.'
}
$svc = Get-CimInstance Win32_Service -Filter "Name='mosquitto'"
if (-not $svc -or $svc.State -ne 'Stopped' -or $svc.StartName -ne 'LocalSystem' -or
    $svc.PathName -ne '"C:\Program Files\mosquitto\mosquitto.exe" run') {
    throw 'El servicio no coincide con la instalación verificada.'
}
if (Get-NetTCPConnection -State Listen -LocalPort 8883 -ErrorAction SilentlyContinue) {
    throw 'El puerto 8883 ya está ocupado.'
}
$config = Get-Content -Raw -LiteralPath (Join-Path $base 'mosquitto.conf')
foreach ($required in @('(?m)^listener 8883 127\.0\.0\.1\s*$', '(?m)^allow_anonymous false\s*$',
                        '(?m)^certfile .+server\.crt\s*$', '(?m)^keyfile .+server\.key\s*$',
                        '(?m)^plugin .+mosquitto_dynamic_security\.dll\s*$')) {
    if ($config -notmatch $required) { throw 'La configuración no coincide con la política TLS privada.' }
}
Set-Service -Name mosquitto -StartupType Automatic
Start-Service -Name mosquitto
$listener = @(Get-NetTCPConnection -State Listen -LocalPort 8883 -ErrorAction Stop)
$svc = Get-CimInstance Win32_Service -Filter "Name='mosquitto'"
if ($svc.State -ne 'Running' -or $listener.Count -ne 1 -or
    $listener[0].LocalAddress -ne '127.0.0.1' -or $listener[0].OwningProcess -ne $svc.ProcessId) {
    Stop-Service -Name mosquitto
    throw 'La verificación del listener privado falló; se detuvo el servicio.'
}
Write-Output 'Mosquitto iniciado en 127.0.0.1:8883. Aún deben verificarse TLS, credenciales y ACL de estado.'
