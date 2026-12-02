<# Registra el supervisor al iniciar sesión en Windows, con la identidad actual.
   Debe ejecutarse con el usuario que puede abrir la credencial DPAPI. #>
$ErrorActionPreference = 'Stop'
$nombre = 'IIC Smart Office - supervisor'
$supervisor = (Resolve-Path (Join-Path $PSScriptRoot 'supervisar_smart_office.ps1')).Path
$existente = Get-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue
if ($existente) {
    if ($existente.Actions.Count -ne 1 -or $existente.Actions[0].Arguments -notlike "*$supervisor*") {
        throw 'Ya existe una tarea con ese nombre y otra configuración; no se modificó.'
    }
}
$usuario = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$argumentos = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $supervisor
$accion = New-ScheduledTaskAction -Execute $powershell -Argument $argumentos -WorkingDirectory (Split-Path $supervisor)
$inicio = New-ScheduledTaskTrigger -AtLogOn -User $usuario
# Además del inicio de sesión, comprobar cada minuto que el supervisor siga
# activo. Sin duración, Windows repite este disparador indefinidamente.
$periodico = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1)
$periodico.Repetition = New-CimInstance -ClassName MSFT_TaskRepetitionPattern `
    -Namespace 'Root/Microsoft/Windows/TaskScheduler' -ClientOnly `
    -Property @{Interval = 'PT1M'; StopAtDurationEnd = $false}
$identidad = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited
$opciones = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger @($inicio, $periodico) -Principal $identidad `
    -Settings $opciones -Description 'Mantiene disponibles el broker privado y el receptor de IIC Smart Office.' -Force | Out-Null
Write-Output "Tarea registrada para $usuario`: $nombre"
