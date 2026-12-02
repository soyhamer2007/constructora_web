from django.urls import path

from . import views


app_name = 'asignaciones'

urlpatterns = [
    path('', views.lista_asignaciones, name='lista'),
    path('crear/', views.crear_asignacion, name='crear'),
    path('<int:pk>/editar/', views.editar_asignacion, name='editar'),
    path('<int:pk>/finalizar/', views.finalizar_asignacion, name='finalizar'),
]
