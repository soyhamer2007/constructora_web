from django.urls import path
from . import views


urlpatterns = [
    path('', views.lista_avances, name='lista_avances'),
    path('nueva-actividad/', views.nueva_actividad, name='nueva_actividad'),
    path('registrar-avance/', views.registrar_avance, name='registrar_avance'),
    path('actividad/<int:id>/editar/', views.editar_actividad, name='editar_actividad'),
    path('proyecto/<int:proyecto_id>/incidencias/nueva/', views.nueva_incidencia, name='nueva_incidencia'),
    path('incidencias/<int:id>/', views.detalle_incidencia, name='detalle_incidencia'),
]
