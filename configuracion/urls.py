from django.urls import path
from . import views
from . import inventario

app_name = 'configuracion'
urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('preferencias-rapidas/', views.preferencias_rapidas, name='preferencias_rapidas'),
    path('notificaciones/', views.notificaciones, name='notificaciones'),
    path('notificaciones/<int:pk>/leida/', views.marcar_leida, name='marcar_leida'),
    path('auditoria/', views.auditoria, name='auditoria'),
    path('movimientos/', inventario.pendientes, name='movimientos'),
    path('movimientos/<int:pk>/<str:decision>/', inventario.resolver_solicitud, name='resolver_movimiento'),
    path('<slug:clave>/', views.seccion, name='seccion'),
]
