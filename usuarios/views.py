from datetime import date
from datetime import timedelta
import secrets
import hashlib
from smtplib import SMTPException

from django.core.validators import validate_email
from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login
from django.contrib.auth import password_validation
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError, connection
from django.db.models import Count, Sum, F, Avg
from django.db.models.functions import TruncMonth
from django.utils import timezone

from trabajadores.models import Trabajador
from proyectos.models import Proyecto
from asistencias.models import Asistencia
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from avance_obra.models import ActividadObra, RegistroAvance
from .models import CodigoVerificacion, PerfilUsuario, SolicitudRegistro
from .forms import RegistroForm
from .permisos import cuenta_habilitada
from .servicios import emitir_codigo, verificar_correo


def _generar_username_desde_email(email):
    base = email.split('@')[0].strip().lower()
    base = ''.join(ch for ch in base if ch.isalnum() or ch in {'-', '_', '.'})
    base = base[:30] or 'usuario'
    username = base
    contador = 1
    while User.objects.filter(username=username).exists():
        username = f'{base}{contador}'
        contador += 1
    return username


def _enviar_codigo_verificacion(usuario, codigo):
    asunto = 'Código de verificación - IIC INGENIEROS'
    mensaje = (
        'IIC INGENIEROS\n\n'
        'Verificación de cuenta\n\n'
        f'Hola {usuario.get_full_name() or usuario.email},\n\n'
        'Hemos recibido una solicitud para crear una cuenta en el Sistema Integral de Gestión de Proyectos de IIC INGENIEROS.\n\n'
        'Tu código de verificación es:\n\n'
        f'{codigo}\n\n'
        'Este código es válido durante 5 minutos.\n\n'
        'No compartas este código con otras personas.\n\n'
        'Si no realizaste esta solicitud, puedes ignorar este mensaje.'
    )
    send_mail(
        subject=asunto,
        message=mensaje,
        from_email=None,
        recipient_list=[usuario.email],
        fail_silently=False,
    )


def _crear_codigo_para_usuario(usuario):
    return emitir_codigo(usuario.pk)


def _correo_parcial(email):
    if '@' not in email:
        return email
    nombre, dominio = email.split('@', 1)
    if len(nombre) <= 2:
        return f'{nombre[:1]}***@{dominio}'
    return f'{nombre[:1]}***@{dominio}'


def login_view(request):
    if request.method == 'POST':
        identificador = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        usuario = User.objects.filter(email__iexact=identificador).select_related('perfil').first()
        if usuario is None:
            return render(request, 'login.html', {
                'error': 'Usuario o contraseña incorrectos, o usuario no autorizado.'
            })

        autenticado = authenticate(
            request,
            username=usuario.username,
            password=password,
        )
        if autenticado is not None and cuenta_habilitada(autenticado):
            login(
                request,
                autenticado,
                backend='django.contrib.auth.backends.ModelBackend',
            )
            return redirect('dashboard')

        return render(request, 'login.html', {
            'error': 'Usuario o contraseña incorrectos, o usuario no autorizado.'
        })

    return render(request, 'login.html')


def registro_view(request):
    if request.method != 'POST':
        return render(request, 'usuarios/registro.html')

    form = RegistroForm(request.POST)
    if not form.is_valid():
        return render(request, 'usuarios/registro.html', {
            'errores': [error for errores in form.errors.values() for error in errores],
            'nombre_completo': request.POST.get('nombre_completo', ''),
            'email': request.POST.get('email', ''),
        })
    nombre, email = form.cleaned_data['nombre_completo'], form.cleaned_data['email']
    try:
        with transaction.atomic():
            # Serializa registros del mismo correo sin cambiar auth_user ni crear otra tabla.
            if connection.vendor == 'postgresql':
                llave = int.from_bytes(hashlib.sha256(email.encode()).digest()[:8], 'big', signed=True)
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_xact_lock(%s)', [llave])
            if User.objects.filter(email__iexact=email).exists():
                raise ValidationError('Ya existe una cuenta con ese correo electrónico.')
            usuario = User.objects.create_user(
                username=_generar_username_desde_email(email), email=email,
                password=form.cleaned_data['password1'], first_name=nombre,
                is_active=False, is_staff=False, is_superuser=False,
            )
            PerfilUsuario.objects.create(usuario=usuario, rol='', activo=False)
            SolicitudRegistro.objects.create(usuario=usuario, nombre_completo=nombre)
            codigo = _crear_codigo_para_usuario(usuario)
            _enviar_codigo_verificacion(usuario, codigo)
    except (SMTPException, OSError, IntegrityError, ValidationError) as exc:
        errores = exc.messages if isinstance(exc, ValidationError) else [
            'No pudimos completar el registro. Vuelve a intentarlo en unos momentos.'
        ]
        return render(request, 'usuarios/registro.html', {'errores': errores, 'nombre_completo': nombre, 'email': email})
    request.session['registro_usuario_id'] = usuario.id
    request.session['registro_email'] = email
    request.session['ultimo_codigo_enviado'] = timezone.now().isoformat()
    return redirect('verificar_codigo')


def reenvio_codigo_view(request):
    usuario_id = request.session.get('registro_usuario_id')
    if not usuario_id:
        return redirect('login')

    if request.method != 'POST':
        return redirect('verificar_codigo')

    usuario = User.objects.filter(pk=usuario_id).select_related('perfil').first()
    if usuario is None:
        return redirect('login')

    ultimo_envio = request.session.get('ultimo_codigo_enviado')
    if ultimo_envio:
        try:
            ultimo_envio_dt = timezone.datetime.fromisoformat(ultimo_envio)
        except ValueError:
            ultimo_envio_dt = None
        if ultimo_envio_dt and timezone.now() - ultimo_envio_dt < timedelta(seconds=60):
            return render(request, 'usuarios/verificar_codigo.html', {
                'error': 'Puedes solicitar otro código en 60 segundos.',
                'email_masked': _correo_parcial(usuario.email),
            })

    try:
        with transaction.atomic():
            codigo = emitir_codigo(usuario.pk, reenvio=True)
            _enviar_codigo_verificacion(usuario, codigo)
    except (ValidationError, SMTPException, OSError) as exc:
        error = ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'No pudimos enviar el código. Inténtalo de nuevo en unos momentos.'
        return render(request, 'usuarios/verificar_codigo.html', {'error': error, 'email_masked': _correo_parcial(usuario.email)})
    request.session['ultimo_codigo_enviado'] = timezone.now().isoformat()
    return redirect('verificar_codigo')


def verificar_codigo(request):
    registro_id = request.session.get('registro_usuario_id')
    if not registro_id:
        return redirect('login')

    usuario = User.objects.filter(pk=registro_id).select_related('perfil').first()
    if usuario is None:
        return redirect('login')

    if request.method == 'POST':
        codigo = request.POST.get('codigo', '').strip()
        try:
            verificar_correo(registro_id, codigo)
        except (ValidationError, SolicitudRegistro.DoesNotExist) as exc:
            return render(request, 'usuarios/verificar_codigo.html', {
                'error': ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'La solicitud no está disponible.',
                'email_masked': _correo_parcial(usuario.email),
            })
        request.session.pop('registro_usuario_id', None)
        request.session.pop('registro_email', None)
        request.session.pop('ultimo_codigo_enviado', None)
        return render(request, 'usuarios/registro_pendiente.html', {
            'mensaje': 'Correo verificado correctamente. Tu solicitud ha sido enviada al administrador para su aprobación.'
        })

    return render(request, 'usuarios/verificar_codigo.html', {
        'email_masked': _correo_parcial(usuario.email),
    })


def _usuario_autorizado(email):
    from django.contrib.auth.models import User

    usuario = User.objects.filter(
        email__iexact=email,
        is_active=True,
    ).select_related('perfil').first()

    if usuario is None:
        return None

    perfil = getattr(usuario, 'perfil', None)
    if perfil is None or not cuenta_habilitada(usuario):
        return None

    return usuario


def solicitar_codigo(request):
    if request.method != 'POST':
        return render(request, 'login.html')

    email = request.POST.get('username', '').strip().lower()
    usuario = _usuario_autorizado(email)

    if usuario is None:
        return render(request, 'login.html', {
            'error': 'Usuario no autorizado. Solicite acceso al administrador.'
        })

    ultimo_envio = request.session.get('ultimo_codigo_enviado')
    if ultimo_envio:
        ultimo_envio = timezone.datetime.fromisoformat(ultimo_envio)
        if timezone.now() - ultimo_envio < timedelta(seconds=60):
            return render(request, 'login.html', {
                'error': 'Espere un minuto antes de solicitar otro código.'
            })

    CodigoVerificacion.objects.filter(
        usuario=usuario,
        usado=False,
    ).update(usado=True)

    codigo = f'{secrets.randbelow(1_000_000):06d}'
    expira = timezone.now() + timedelta(minutes=5)
    CodigoVerificacion.objects.create(
        usuario=usuario,
        codigo=codigo,
        expira=expira,
    )

    send_mail(
        subject='Código de acceso - IIC INGENIEROS',
        message=(
            f'Estimado usuario:\n\n'
            f'Su código temporal de acceso es:\n\n'
            f'{codigo}\n\n'
            f'Este código vence en 5 minutos.\n'
            f'No comparta este código.'
        ),
        from_email=None,
        recipient_list=[usuario.email],
        fail_silently=False,
    )

    request.session['usuario_codigo_id'] = usuario.id
    request.session['ultimo_codigo_enviado'] = timezone.now().isoformat()
    return redirect('verificar_codigo')


@login_required
def dashboard_view(request):
    from configuracion.permisos import puede_consultar
    from django.core.exceptions import PermissionDenied
    from .dashboard import construir_dashboard
    if not puede_consultar(request.user, 'proyectos'):
        raise PermissionDenied
    contexto = construir_dashboard(request.user, request.GET)
    contexto.update(usuario=request.user, perfil=getattr(request.user, 'perfil', None))
    return render(request, 'dashboard.html', contexto)
