"""Lecturas sin escrituras implícitas; los cambios pasan por formularios validados."""
from django.core.exceptions import ObjectDoesNotExist
from . import models


SECCIONES = {
    'empresa': models.CompanyConfiguration, 'proyectos': models.ProjectConfiguration,
    'inventario': models.InventoryConfiguration, 'finanzas': models.FinancialConfiguration,
    'notificaciones': models.NotificationConfiguration, 'seguridad': models.SecurityConfiguration,
    'ia': models.AIConfiguration, 'reportes': models.ReportConfiguration,
    'evidencias': models.EvidenceConfiguration, 'sistema': models.SystemConfiguration,
}


def obtener_configuracion(nombre):
    modelo = SECCIONES[nombre]
    return modelo.objects.filter(pk=1).first() or modelo()


def obtener_empresa():
    return obtener_configuracion('empresa')


def obtener_preferencias(usuario):
    return models.UserPreference.objects.filter(usuario=usuario).first() or models.UserPreference(usuario=usuario)


def puede_administrar(usuario):
    from usuarios.permisos import puede_gestionar_solicitudes
    return puede_gestionar_solicitudes(usuario)


def opciones_catalogo(ambito, *, actual=None):
    from proyectos.models import Proyecto, EvidenciaProyecto
    from gastos.models import Gasto
    from django.db.models import Q
    opciones = list(models.CatalogOption.objects.filter(ambito=ambito).filter(
        Q(activo=True) | Q(codigo=actual or '')
    ).values_list('codigo', 'nombre'))
    if not models.CatalogOption.objects.filter(ambito=ambito).exists():
        opciones = {'proyectos': Proyecto.ESTADOS, 'finanzas': Gasto.CATEGORIAS,
                    'evidencias': EvidenciaProyecto.Categoria.choices}[ambito]
    if actual and actual not in dict(opciones):
        opciones = [*opciones, (actual, actual)]
    return opciones


def datos_preferencias(preferencia):
    return {'compact': preferencia.menu_compacto, 'dense': preferencia.tablas_compactas,
            'pageSize': preferencia.filas_por_pagina, 'tema': preferencia.tema}
