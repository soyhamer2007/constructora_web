from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from iot_ambiental.models import DispositivoIoT, ZonaProyecto
from iot_ambiental.services.adaptador_mqtt import SENSORES
from proyectos.models import Proyecto


class Command(BaseCommand):
    help = 'Prepara dispositivos simulados en una base aislada de demostración.'

    def add_arguments(self, parser):
        parser.add_argument('--proyecto-id', type=int, required=True)
        parser.add_argument('--zona', required=True, help='Código de la zona de demostración')
        parser.add_argument('--prefijo', default='esp32-wokwi-01')
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--confirmar', action='store_true')

    def handle(self, *args, **o):
        if not getattr(settings, 'IOT_DEMO_ISOLATED_SETTINGS', False):
            raise CommandError('La provisión exige config.settings_iot_demo y una base separada.')
        if not o['dry_run'] and not o['confirmar']:
            raise CommandError('Use --dry-run para revisar o --confirmar para insertar.')
        if not o['zona'] or slugify(o['zona']) != o['zona'] or not o['prefijo'] or slugify(o['prefijo']) != o['prefijo']:
            raise CommandError('Zona y prefijo deben ser slugs en minúsculas.')
        proyecto = Proyecto.objects.filter(pk=o['proyecto_id']).first()
        if proyecto is None:
            raise CommandError('Proyecto inexistente.')
        with transaction.atomic():
            zona = ZonaProyecto.objects.filter(proyecto=proyecto, codigo=o['zona']).first()
            self.stdout.write(f'Proyecto {proyecto.pk}: {proyecto.nombre}; zona {o["zona"]}: ' + ('existente' if zona else 'crear'))
            if zona is None and not o['dry_run']:
                zona = ZonaProyecto.objects.create(proyecto=proyecto, codigo=o['zona'], nombre='Demostración ' + o['zona'])
            if zona and not zona.activa:
                raise CommandError('La zona seleccionada está inactiva.')
            for campo, (tipo, unidad) in SENSORES.items():
                codigo = f'{o["prefijo"]}-{campo}'
                d = DispositivoIoT.objects.filter(codigo=codigo).first()
                if d and (zona is None or d.zona_id != zona.pk or d.tipo_sensor != tipo or d.unidad_medida != unidad or d.estado != 'ACTIVO'):
                    raise CommandError(f'Conflicto de dispositivo: {codigo}')
                self.stdout.write(f'{codigo}: ' + ('existente' if d else 'crear') + f' ({tipo}, {unidad})')
                if not d and not o['dry_run']:
                    DispositivoIoT.objects.create(zona=zona, codigo=codigo, nombre=f'Demo {tipo}',
                        tipo_sensor=tipo, unidad_medida=unidad, intervalo_segundos=5)
            if zona:
                self.stdout.write(f'MQTT_ZONE_ID={zona.pk}')
