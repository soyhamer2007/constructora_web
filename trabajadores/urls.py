from django.urls import path
from . import views


urlpatterns = [
    path('', views.lista_trabajadores, name='lista_trabajadores'),
    path('buscar/', views.buscar_trabajadores, name='buscar_trabajadores'),
    path('qr/<int:id>/', views.generar_qr_trabajador, name='generar_qr_trabajador'),
    path('fotocheck/<int:id>/', views.descargar_fotocheck, name='descargar_fotocheck'),
    path('credencial/<int:id>/', views.ver_credencial, name='ver_credencial'),

    path(
        'nuevo/',
        views.nuevo_trabajador,
        name='nuevo_trabajador'
    ),

    path(
        'editar/<int:id>/',
        views.editar_trabajador,
        name='editar_trabajador'
    ),

    path(
        'eliminar/<int:id>/',
        views.eliminar_trabajador,
        name='eliminar_trabajador'
    ),
]
