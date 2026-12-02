from django.urls import path
from . import views


urlpatterns = [
    path('', views.lista_materiales, name='lista_materiales'),
    path('nuevo/', views.nuevo_material, name='nuevo_material'),
    path('editar/<int:id>/', views.editar_material, name='editar_material'),
    path('eliminar/<int:id>/', views.eliminar_material, name='eliminar_material'),
    path('movimiento/nuevo/', views.nuevo_movimiento_material, name='nuevo_movimiento_material'),
]
