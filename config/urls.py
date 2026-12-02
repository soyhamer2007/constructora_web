from django.contrib import admin
from django.urls import path, include
from usuarios import legal_views


urlpatterns = [
    path('politica-privacidad/', legal_views.politica_privacidad, name='politica_privacidad'),
    path('terminos-condiciones/', legal_views.terminos_condiciones, name='terminos_condiciones'),
    path('admin/', admin.site.urls),

    path('', include('usuarios.urls')),

    path('trabajadores/', include('trabajadores.urls')),

    path('asignaciones/', include('asignaciones.urls')),

    path('proyectos/', include('proyectos.urls')),

    path('asistencias/', include('asistencias.urls')),

    path('gastos/', include('gastos.urls')),

    path('materiales/', include('materiales.urls')),

    path('avance-obra/', include('avance_obra.urls')),
    path('reportes/', include('reportes.urls')),
    path('configuracion/', include('configuracion.urls')),
    path('iot-ambiental/', include('iot_ambiental.urls')),

    # Asistente IA
    path('asistente-ia/', include('asistente_ia.urls')),
]                                                                                                                                                                                                                                   
