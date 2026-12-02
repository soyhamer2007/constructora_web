"""Interpreta entidades e intención sin ejecutar consultas empresariales."""
import re

from asistente_ia.servicios.clasificador import (
    detectar_intencion, detectar_intencion_por_reglas, normalizar_texto,
)
from asistente_ia.servicios.consultas import nombres_proyectos
from asistente_ia.servicios.entidades import extraer_entidades


def analizar_pregunta(pregunta, *, proyectos=None, contexto=None):
    """Los nombres resueltos no aportan palabras a la intención.

    Por ejemplo, «gastos de Hotel Progreso» pide gastos y no una comparación
    con avance. La regla se expone para distinguir una selección por nombre
    de una nueva consulta mientras existe una intención pendiente.
    """
    entidades = extraer_entidades(pregunta, proyectos=proyectos, contexto=contexto)
    texto = normalizar_texto(entidades.get("texto_consulta", pregunta))
    proyecto = entidades["proyecto"]
    nombres = ([proyecto.nombre] if proyecto is not None else
               nombres_proyectos(entidades["candidatos"], proyectos=proyectos)
               if entidades["candidatos"] else [])
    for nombre in sorted(set(map(normalizar_texto, nombres)), key=len, reverse=True):
        texto = re.sub(rf"(?<!\w){re.escape(nombre)}(?!\w)", " ", texto)
    texto = " ".join(texto.split())
    regla = detectar_intencion_por_reglas(texto)
    return {
        "entidades": entidades, "texto_intencion": texto,
        "regla": regla, "intencion": regla or detectar_intencion(texto),
    }
