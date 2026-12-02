from .servicios import obtener_empresa, obtener_preferencias, obtener_configuracion, puede_administrar, datos_preferencias
from .permisos import MATRIZ, puede_consultar
from .notificaciones import notificaciones_visibles


def configuracion_erp(request):
    if not request.user.is_authenticated:
        return {}
    preferencias = obtener_preferencias(request.user)
    query = request.GET.copy()
    query.pop('page', None)
    return {'pagination_query': query.urlencode(), 'empresa_config': obtener_empresa(), 'erp_preferencias': datos_preferencias(preferencias),
            'erp_puede_administrar': puede_administrar(request.user),
            'erp_ia_habilitada': obtener_configuracion('ia').habilitado,
            'erp_permisos': {modulo: puede_consultar(request.user, modulo) for modulo in MATRIZ},
            'erp_notificaciones_pendientes': notificaciones_visibles(request.user).filter(leida=False).count()}
