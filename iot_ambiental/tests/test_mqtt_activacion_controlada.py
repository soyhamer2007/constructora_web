import os
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, override_settings

from iot_ambiental.management.commands.activar_mqtt_controlado import ejecutar_acotado


TOPICO = 'iic/smart-office/oficina-1/esp32-smart-office-01/telemetria'


@override_settings(
    DATABASES={'default': {'ENGINE': 'django.db.backends.postgresql', 'NAME': 'constructora_db'}},
    MQTT_MODE='secure', MQTT_HOST='localhost', MQTT_PORT=8883, MQTT_TOPIC=TOPICO,
    MQTT_DEVICE='ESP32-SMART-OFFICE-01', MQTT_DEVICE_PREFIX='esp32-smart-office-01',
    MQTT_USERNAME='django_iic', MQTT_PASSWORD='test', MQTT_CA_FILE='test-ca',
)
class ActivacionControladaTests(SimpleTestCase):
    def ejecutar(self, resultado=None, error=None, base_sql='constructora_db'):
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value.fetchone.return_value = (base_sql,)
        modulo = 'iot_ambiental.management.commands.activar_mqtt_controlado.'
        with patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': 'config.settings'}), \
             patch(modulo + 'version_contrato', return_value=2), \
             patch(modulo + 'validar_configuracion', return_value=1), \
             patch(modulo + 'transaction.atomic', return_value=nullcontext()), \
             patch(modulo + 'connection', conn), \
             patch(modulo + 'ejecutar_acotado', return_value=resultado, side_effect=error) as proceso:
            call_command('activar_mqtt_controlado')
        return proceso

    def test_configuracion_autorizada_arranca_hijo_con_limites(self):
        proceso = self.ejecutar(resultado=SimpleNamespace(returncode=0))
        comando = proceso.call_args.args[0]
        self.assertEqual(comando[-7:], [
            'consumir_mqtt_ambiental', '--recuperar-bd', '--max-paquetes', '10',
            '--duracion-segundos', '300', '--prueba-conservar-dispositivos',
        ])

    def test_destino_sql_inesperado_no_inicia_proceso(self):
        with self.assertRaisesMessage(CommandError, 'base PostgreSQL conectada no es constructora_db'):
            self.ejecutar(resultado=SimpleNamespace(returncode=0), base_sql='otra')

    def test_ejecucion_no_impone_terminacion_forzosa(self):
        with patch('iot_ambiental.management.commands.activar_mqtt_controlado.subprocess.run',
                   return_value=SimpleNamespace(returncode=0)) as run:
            ejecutar_acotado([sys.executable, '-B', '-c', 'pass'])
        run.assert_called_once_with([sys.executable, '-B', '-c', 'pass'], check=False)
