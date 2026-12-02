"""Selector paginado que conserva los IDs de las opciones mostradas."""
from django.conf import settings
from django.core.paginator import Paginator

from proyectos.models import Proyecto
from asistente_ia.servicios.contexto import obtener_contexto
from asistente_ia.servicios.entidades import filtrar_proyectos_por_ubicacion


def listar_proyectos(proyectos=None):
    """API histórica. El chat usa solicitar_seleccion_proyecto, que pagina."""
    queryset = Proyecto.objects.all() if proyectos is None else proyectos
    return list(queryset.order_by("pk").values("id", "nombre"))


def solicitar_seleccion_proyecto(contexto=None, *, proyectos=None, pagina=1,
                                filtro="", candidatos=None, mensaje=None, estados=None,
                                ubicacion=None):
    contexto = obtener_contexto(contexto)
    queryset = Proyecto.objects.all() if proyectos is None else proyectos
    if estados:
        queryset = queryset.filter(estado__in=estados)
    if ubicacion:
        queryset = filtrar_proyectos_por_ubicacion(queryset, ubicacion)
    if candidatos is not None:
        queryset = queryset.filter(pk__in=candidatos)
    if filtro:
        queryset = queryset.filter(nombre__icontains=filtro)
    tamano = max(1, min(int(getattr(settings, "ASISTENTE_PROYECTOS_POR_PAGINA", 10)), 50))
    paginador = Paginator(queryset.order_by("pk").values("id", "nombre", "ubicacion"), tamano)
    pagina_actual = paginador.get_page(pagina)
    opciones = list(pagina_actual.object_list)
    contexto.update({
        "estado": "esperando_proyecto", "opciones_proyecto": opciones,
        "pagina": pagina_actual.number, "filtro_proyectos": filtro,
        "candidatos": candidatos,
        "estados_proyectos": estados,
        "ubicacion_proyectos": ubicacion,
    })
    if not opciones:
        respuesta = ("No encontré proyectos con ese nombre. Escriba «todos» para ver el catálogo."
                     if filtro or candidatos is not None else
                     "No encontré proyectos con esos filtros. Escriba «todos» para ver el catálogo."
                     if estados or ubicacion else "No existen proyectos registrados.")
        mensaje_visual = respuesta
    else:
        respuesta = mensaje or (
            "Tengo varios proyectos registrados. Seleccione el proyecto que desea consultar."
            if paginador.count > 1 else "Seleccione el proyecto que desea consultar."
        )
        mensaje_visual = respuesta
        respuesta += "\n\n" + "\n".join(
            f"{numero}. {p['nombre']} — {p['ubicacion']} (ID {p['id']})"
            for numero, p in enumerate(opciones, 1)
        )
        respuesta += f"\n\nPágina {pagina_actual.number} de {paginador.num_pages}."
        respuesta += " Responda con el número de esta página o el nombre del proyecto."
        if pagina_actual.has_next():
            respuesta += " Escriba «siguiente» para ver más."
        if pagina_actual.has_previous():
            respuesta += " Escriba «anterior» para regresar."
        respuesta += " Puede filtrar con «buscar nombre», ver «todos» o «cancelar»."
    return {
        "respuesta": respuesta, "mensaje_visual": mensaje_visual,
        "tipo": "seleccion_proyecto", "proyectos": opciones,
        "pagina": pagina_actual.number, "total_paginas": paginador.num_pages,
        "total_proyectos": paginador.count,
    }
