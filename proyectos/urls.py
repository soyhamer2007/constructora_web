from django.urls import path
from . import views
from . import views_evidencias


urlpatterns = [
    path('', views.lista_proyectos, name='lista_proyectos'),
    path('nuevo/', views.nuevo_proyecto, name='nuevo_proyecto'),
    path('editar/<int:id>/', views.editar_proyecto, name='editar_proyecto'),
    path('eliminar/<int:id>/', views.eliminar_proyecto, name='eliminar_proyecto'),
    path('<int:id>/', views_evidencias.detalle_proyecto, name='detalle_proyecto'),
    path('<int:id>/evidencias/', views_evidencias.evidencias_proyecto, name='evidencias_proyecto'),
    path('<int:id>/evidencias/nueva/', views_evidencias.subir_evidencia, name='subir_evidencia'),
    path('<int:id>/evidencias/<int:evidencia_id>/', views_evidencias.detalle_evidencia, name='detalle_evidencia'),
    path('<int:id>/evidencias/<int:evidencia_id>/eliminar/', views_evidencias.eliminar_evidencia, name='eliminar_evidencia'),
    path('<int:id>/evidencias/<int:evidencia_id>/archivo/<str:variante>/', views_evidencias.archivo_evidencia, name='archivo_evidencia'),
]
