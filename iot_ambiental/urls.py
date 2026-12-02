from django.urls import path
from . import views

app_name = "iot_ambiental"
urlpatterns = [
    path("smart-office/", views.smart_office, name="smart_office"),
    path("smart-office/datos/", views.smart_office_datos, name="smart_office_datos"),
    path("proyectos/<int:proyecto_id>/dispositivos/", views.dispositivos_proyecto, name="dispositivos_proyecto"),
    path("proyectos/<int:proyecto_id>/dispositivos/<int:dispositivo_id>/mediciones/", views.mediciones_dispositivo, name="mediciones_dispositivo"),
]
