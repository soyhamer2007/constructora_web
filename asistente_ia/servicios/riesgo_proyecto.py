from functools import lru_cache
from pathlib import Path
from pickle import UnpicklingError

from django.db.models import Sum, Avg
from django.utils import timezone

from asistente_ia.servicios.consultas import resolver_proyecto
from avance_obra.models import ActividadObra
from gastos.models import Gasto


class ModeloRiesgoNoDisponible(RuntimeError):
    """Los artefactos de predicción no pueden cargarse en este despliegue."""


@lru_cache(maxsize=1)
def _cargar_modelos_riesgo():
    import joblib

    directorio = Path(__file__).resolve().parent.parent / "modelos_ia"
    return (
        joblib.load(directorio / "modelo_riesgo.pkl"),
        joblib.load(directorio / "encoder_riesgo.pkl"),
    )


def obtener_datos_riesgo(nombre_proyecto):

    proyecto, error = resolver_proyecto(nombre_proyecto)
    if error:
        return error



    # ==========================
    # AVANCE DEL PROYECTO
    # ==========================

    avance = ActividadObra.objects.filter(
        proyecto=proyecto
    ).aggregate(
        promedio=Avg("porcentaje_avance")
    )


    porcentaje_avance = avance["promedio"] or 0



    # ==========================
    # ACTIVIDADES RETRASADAS
    # ==========================

    retrasos = ActividadObra.objects.filter(
        proyecto=proyecto,
        estado="retrasado"
    ).count()



    # ==========================
    # GASTOS
    # ==========================

    gastos = Gasto.objects.filter(
        proyecto=proyecto
    ).exclude(estado="anulado").aggregate(
        total=Sum("monto")
    )


    gasto_total = gastos["total"] or 0



    # ==========================
    # TIEMPO DEL PROYECTO
    # ==========================

    dias = (
        timezone.localdate()
        -
        proyecto.fecha_inicio
    ).days



    return {

        "estado": "ok",

        "proyecto": proyecto.nombre,

        "avance": float(porcentaje_avance),

        "retrasos": retrasos,

        "gasto": float(gasto_total),

        "dias": dias

    }


def predecir_riesgo(datos):

    try:
        import pandas as pd

        modelo, encoder = _cargar_modelos_riesgo()
    except (OSError, ImportError, ValueError, EOFError, AttributeError, UnpicklingError) as exc:
        raise ModeloRiesgoNoDisponible(
            "El modelo de riesgo no está disponible en este momento."
        ) from exc

    entrada = pd.DataFrame(
        [
            {
                "avance": datos["avance"],
                "retrasos": datos["retrasos"],
                "gasto": datos["gasto"],
                "dias": datos["dias"]
            }
        ]
    )

    resultado = modelo.predict(
        entrada
    )

    riesgo = encoder.inverse_transform(
        resultado
    )

    return riesgo[0]
