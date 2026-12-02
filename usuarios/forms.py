from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import PerfilUsuario
from .permisos import cuenta_habilitada


class RegistroForm(forms.Form):
    nombre_completo = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=254)
    password1 = forms.CharField(strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(strip=False, widget=forms.PasswordInput)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('Ya existe una cuenta con ese correo electrónico.')
        return email

    def clean(self):
        datos = super().clean()
        password = datos.get('password1')
        if password and password != datos.get('password2'):
            self.add_error('password2', 'Las contraseñas no coinciden.')
        if password:
            usuario = User(email=datos.get('email', ''), first_name=datos.get('nombre_completo', ''))
            try:
                password_validation.validate_password(password, usuario)
            except ValidationError as exc:
                self.add_error('password1', exc)
        return datos


class AprobarSolicitudForm(forms.Form):
    rol = forms.ChoiceField(label='Rol autorizado', choices=[('', 'Selecciona un rol')] + PerfilUsuario.ROLES)


class RechazarSolicitudForm(forms.Form):
    motivo = forms.CharField(label='Motivo del rechazo', max_length=500, widget=forms.Textarea(attrs={'rows': 4}))


class AccesoAdminForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not cuenta_habilitada(user):
            raise ValidationError('Esta cuenta no está habilitada para acceder al sistema.', code='cuenta_no_habilitada')


class GestionCuentaForm(forms.Form):
    motivo = forms.CharField(label='Motivo del retiro de acceso', max_length=500,
                             widget=forms.Textarea(attrs={'rows': 3}), required=False)
    confirmar = forms.BooleanField(label='Confirmo esta acción sobre la cuenta indicada.')

    def __init__(self, *args, accion, **kwargs):
        super().__init__(*args, **kwargs)
        if accion == 'retirar':
            self.fields['motivo'].required = True
        else:
            self.fields.pop('motivo')
