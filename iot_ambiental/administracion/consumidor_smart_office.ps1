<# Lanzador supervisable. No se ejecuta ni se registra automáticamente.
   Ejecutar solo con autorización y con el perfil Windows que protegió la credencial DPAPI. #>
param([switch]$Activar)
$ErrorActionPreference = 'Stop'
if (-not $Activar) { throw 'Falta -Activar; la ingesta requiere autorización expresa.' }
$mutex = New-Object System.Threading.Mutex($false, 'Local\IICSmartOfficeConsumer')
$adquirido = $false
try {
try { $adquirido = $mutex.WaitOne(0) }
catch [System.Threading.AbandonedMutexException] { $adquirido = $true }
if (-not $adquirido) { exit 0 }
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $project 'venv\Scripts\python.exe'
$base = 'C:\Users\HP\AppData\Local\IIC-Smart-Office\broker-private'
$env:DJANGO_SETTINGS_MODULE = 'config.settings'
$env:MQTT_MODE = 'secure'
$env:MQTT_HOST = 'localhost'
$env:MQTT_PORT = '8883'
$env:MQTT_TOPIC = 'iic/smart-office/oficina-1/esp32-smart-office-01/telemetria'
# La verificación de actualidad usa un canal separado para la estación local.
Remove-Item Env:MQTT_STATUS_TOPIC -ErrorAction SilentlyContinue
$env:MQTT_CHALLENGE_TOPIC = 'iic/smart-office/oficina-1/esp32-smart-office-01/desafio'
$env:MQTT_DEVICE = 'ESP32-SMART-OFFICE-01'
$env:MQTT_DEVICE_PREFIX = 'esp32-smart-office-01'
$env:MQTT_USERNAME = 'django_iic'
$env:MQTT_CONTRACT_VERSION = '2'
$env:MQTT_OFFICE_ID = '1'
$env:MQTT_CA_FILE = Join-Path $base 'ca.crt'
if (-not (Test-Path -LiteralPath $env:MQTT_CA_FILE) -or -not (Test-Path -LiteralPath $python)) {
    throw 'Falta Python o la CA configurada.'
}
$secure = ConvertTo-SecureString (Get-Content -Raw -LiteralPath (Join-Path $base 'django_iic.dpapi'))
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $env:MQTT_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
try {
    Push-Location $project
    $preflight = @'
import django
from django.conf import settings
from django.db import connection, transaction
django.setup()
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute('SELECT current_database()')
        if settings.DATABASES['default']['NAME'] != 'constructora_db' or cursor.fetchone()[0] != 'constructora_db':
            raise SystemExit('Destino PostgreSQL no autorizado')
        cursor.execute("SELECT 1 FROM django_migrations WHERE app=%s AND name=%s", ['iot_ambiental', '0004_paqueteoficina_estadoestacionoficina'])
        if not cursor.fetchone(): raise SystemExit('Migración IoT 0004 no aplicada')
'@
    $preflight | & $python -B -
    if ($LASTEXITCODE -ne 0) { throw 'Preflight falló; no se inicia la ingesta.' }
    & $python -B manage.py consumir_mqtt_ambiental --recuperar-bd
    exit $LASTEXITCODE
} finally {
    Pop-Location
    Remove-Item Env:MQTT_PASSWORD -ErrorAction SilentlyContinue
}
} finally {
    if ($adquirido) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
