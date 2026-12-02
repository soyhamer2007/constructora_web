import json
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from iot_ambiental.services.protocolo_estado import captura_actual_verificable, estado_verificable, validar_estado


class ProtocoloEstadoTests(SimpleTestCase):
    def datos(self):
        return {'version': 1, 'simulado': True, 'dispositivo': 'esp', 'boot_id': 'a'*32,
                'estado': 'ONLINE', 'emision_unix': 1800000000, 'captura_unix': 1799999999,
                'secuencia_telemetria': 8, 'captura_telemetria_unix': 1799999999,
                'estado_lecturas': {'temperatura': 'fallo', 'humedad': 'fallo',
                                    'iluminacion': 'ok', 'movimiento': 'no_disponible'}}

    def validar(self, datos):
        return validar_estado(json.dumps(datos).encode(), topico='oficina/estado',
            topico_autorizado='oficina/estado', emisor='esp', ahora_unix=1800000001)

    def test_diagnostico_y_evidencia_en_vivo(self):
        datos = self.validar(self.datos())
        self.assertEqual(datos['estado_lecturas']['temperatura'], 'fallo')
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000001, max_edad=15,
            es_retenido=False, suscripcion_efimera=True), 'ONLINE')
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000020, max_edad=15,
            es_retenido=False, suscripcion_efimera=True), 'NO_VERIFICADO')
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000001, max_edad=15,
            es_retenido=True, suscripcion_efimera=True), 'NO_VERIFICADO')
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000001, max_edad=15,
            es_retenido=False, suscripcion_efimera=False), 'NO_VERIFICADO')

    def test_offline_solo_en_suscripcion_efimera(self):
        datos = self.datos()
        for clave in ('emision_unix', 'captura_unix', 'secuencia_telemetria', 'captura_telemetria_unix', 'estado_lecturas'): datos.pop(clave)
        datos['estado'] = 'OFFLINE'
        datos = self.validar(datos)
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000001, max_edad=15,
            es_retenido=False, suscripcion_efimera=True, boot_actual='a'*32), 'DESCONECTADO')
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000001, max_edad=15,
            es_retenido=False, suscripcion_efimera=True, boot_actual='b'*32), 'NO_VERIFICADO')
        self.assertEqual(estado_verificable(datos, ahora_unix=1800000001, max_edad=15,
            es_retenido=True, suscripcion_efimera=True), 'NO_VERIFICADO')

    def test_solo_la_muestra_exacta_y_actual_puede_correlacionarse(self):
        datos = self.validar(self.datos())
        args = dict(ahora_unix=1800000001, max_edad=15, es_retenido=False, suscripcion_efimera=True)
        self.assertEqual(captura_actual_verificable(datos, {'boot_id': 'a'*32, 'secuencia': 8}, **args), 1799999999)
        self.assertIsNone(captura_actual_verificable(datos, {'boot_id': 'a'*32, 'secuencia': 7}, **args))
        self.assertIsNone(captura_actual_verificable(datos, {'boot_id': 'b'*32, 'secuencia': 8}, **args))
        antiguo = dict(datos, captura_telemetria_unix=1799999900)
        self.assertIsNone(captura_actual_verificable(antiguo, {'boot_id': 'a'*32, 'secuencia': 8}, **args))

    def test_rechaza_datos_no_autorizados_o_ambiguos(self):
        for clave, valor in [('simulado', False), ('dispositivo', 'otra'), ('boot_id', 'x'),
                             ('emision_unix', 1800000100), ('captura_unix', True),
                             ('estado_lecturas', {'temperatura': 'ok'})]:
            datos = self.datos(); datos[clave] = valor
            with self.subTest(campo=clave), self.assertRaises(ValidationError): self.validar(datos)
        with self.assertRaises(ValidationError):
            validar_estado(b'{"version":1,"version":1}', topico='x', topico_autorizado='x',
                           emisor='esp', ahora_unix=1800000001)
