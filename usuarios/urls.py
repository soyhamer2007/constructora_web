from django.contrib.auth import views as auth_views
from django.urls import path
from . import solicitudes_views
from .views import (
    dashboard_view,
    login_view,
    reenvio_codigo_view,
    registro_view,
    verificar_codigo,
)

urlpatterns = [
    path('usuarios/solicitudes/', solicitudes_views.solicitudes, name='solicitudes_acceso'),
    path('usuarios/solicitudes/<int:pk>/', solicitudes_views.detalle_solicitud, name='detalle_solicitud'),
    path('usuarios/solicitudes/<int:pk>/resolver/', solicitudes_views.decidir_solicitud, name='decidir_solicitud'),
    path('usuarios/solicitudes/<int:pk>/cuenta/<str:accion>/', solicitudes_views.gestion_cuenta, name='gestionar_cuenta'),
    path("", login_view, name="login"),
    path("registrarse/", registro_view, name="registro"),
    path("verificar-codigo/", verificar_codigo, name="verificar_codigo"),
    path("reenviar-codigo/", reenvio_codigo_view, name="reenviar_codigo"),
    path("cambiar-contrasena/", auth_views.PasswordResetView.as_view(
        template_name="registration/password_reset_form.html",
        email_template_name="registration/password_reset_email.html",
        subject_template_name="registration/password_reset_subject.txt",
    ), name="password_reset"),
    path("cambiar-contrasena/enviado/", auth_views.PasswordResetDoneView.as_view(
        template_name="registration/password_reset_done.html",
    ), name="password_reset_done"),
    path("cambiar-contrasena/confirmar/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="registration/password_reset_confirm.html",
    ), name="password_reset_confirm"),
    path("cambiar-contrasena/completado/", auth_views.PasswordResetCompleteView.as_view(
        template_name="registration/password_reset_complete.html",
    ), name="password_reset_complete"),
    path("dashboard/", dashboard_view, name="dashboard"),
    path("logout/", auth_views.LogoutView.as_view(next_page="login"), name="logout"),
]
