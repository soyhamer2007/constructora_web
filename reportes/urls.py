from django.urls import path
from . import views

app_name = 'reportes'
urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('pdf/<str:tipo>/', views.descargar_pdf, name='pdf'),
    path('excel/<str:tipo>/', views.descargar_excel, name='excel'),
]
