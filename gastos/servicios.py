from decimal import Decimal

from django.db.models import Sum
from configuracion.servicios import obtener_configuracion


def resumen_financiero(proyecto):
    gastos = proyecto.gastos.exclude(estado='anulado')
    total = gastos.aggregate(total=Sum('monto'))['total'] or Decimal('0')
    presupuesto = proyecto.presupuesto_aprobado
    saldo = presupuesto - total if presupuesto is not None else None
    desviacion = total - presupuesto if presupuesto is not None else None
    porcentaje = (desviacion / presupuesto * 100) if presupuesto else None
    consumo = (total / presupuesto * 100) if presupuesto else None
    umbral = getattr(obtener_configuracion('finanzas'), 'umbral_presupuesto', 90)
    estado = 'sin_presupuesto' if presupuesto is None else (
        'excedido' if total > presupuesto else 'proximo' if consumo is not None and consumo >= umbral else 'disponible'
    )
    return {'presupuesto': presupuesto, 'gasto': total, 'saldo': saldo,
            'desviacion': desviacion, 'desviacion_porcentual': porcentaje,
            'consumo_porcentual': consumo, 'estado': estado, 'umbral': umbral,
            'por_categoria': gastos.values('categoria').annotate(total=Sum('monto')).order_by('categoria')}
