"""Entidades nombradas del catálogo vigente, sin incluir documentos personales."""
import re

from django.db.models import Q
from rapidfuzz import fuzz

from asignaciones.models import AsignacionProyecto
from avance_obra.models import ActividadObra
from materiales.models import Material
from trabajadores.models import Trabajador
from asistente_ia.servicios.clasificador import normalizar_texto


def _catalogo(tipo, proyectos):
    if tipo == "actividad":
        return ActividadObra.objects.filter(proyecto__in=proyectos).values_list("pk", "nombre")
    if tipo == "material":
        return Material.objects.filter(movimientos__proyecto__in=proyectos).distinct().values_list("pk", "nombre")
    ids = AsignacionProyecto.objects.filter(proyecto__in=proyectos).values("trabajador_id")
    return Trabajador.objects.filter(
        Q(pk__in=ids) | Q(asistencias__proyecto__in=proyectos),
    ).distinct().values_list("pk", "nombres", "apellidos")


def extraer_operativas(texto, proyectos):
    """Reconoce «actividad X», «material X», «trabajador X» e IDs explícitos.

    Las coincidencias aproximadas se ofrecen para confirmación, nunca se aplican
    como filtros sin selección. El catálogo recibido limita todas las entidades.
    """
    limpio = normalizar_texto(texto)
    entidades = {}
    for tipo in ("actividad", "material", "trabajador"):
        patron = rf"\b{tipo}\s+(.+?)(?=\s+(?:del?|en el|de la)\s+(?:proyecto|obra)\b|$)"
        coincidencia = re.search(patron, limpio)
        if not coincidencia:
            continue
        referencia = coincidencia.group(1).strip()
        referencia = re.split(r"\b(?:desde|hasta|durante|entre)\b", referencia)[0].strip()
        if not referencia:
            continue
        filas = _catalogo(tipo, proyectos).order_by("pk").iterator(chunk_size=500)
        exactos, parciales, aproximados = [], [], []
        numero = re.fullmatch(r"(?:id )?([0-9]+)", referencia)
        for fila in filas:
            nombre = " ".join(fila[1:])
            normalizado = normalizar_texto(nombre)
            opcion = {"id": fila[0], "nombre": nombre}
            if (numero and fila[0] == int(numero.group(1))) or normalizado == referencia:
                exactos.append(opcion)
            elif not numero and set(referencia.split()) <= set(normalizado.split()):
                parciales.append(opcion)
            elif len(referencia) >= 5 and fuzz.ratio(referencia, normalizado) >= 88:
                aproximados.append(opcion)
        candidatos = exactos or parciales or aproximados
        entidad = {"referencia": referencia, "candidatos": candidatos[:20]}
        if len(exactos or parciales) == 1:
            entidad.update((exactos or parciales)[0])
            entidad["candidatos"] = []
        entidades[tipo] = entidad
        limpio = limpio[:coincidencia.start(1)] + limpio[coincidencia.start(1):].replace(referencia, "", 1)
    return entidades, " ".join(limpio.split())
