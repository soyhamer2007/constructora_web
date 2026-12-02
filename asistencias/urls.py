from django.urls import path
from . import views


urlpatterns = [

    path(
        '',
        views.lista_asistencias,
        name='lista_asistencias'
    ),

    path(
        'registrar/',
        views.registrar_asistencia,
        name='registrar_asistencia'
    ),

    path(
        'escanear/',
        views.escanear_qr,
        name='escanear_qr'
    ),

    path( 
        'buscar-trabajador-qr/', 
        views.buscar_trabajador_qr, 
        name='buscar_trabajador_qr' 
    ),

    path(
        'registrar-qr/',
        views.registrar_asistencia_qr,
        name='registrar_asistencia_qr'
    ),

]