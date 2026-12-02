from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from configuracion.permisos import puede_consultar
from configuracion.servicios import obtener_configuracion
from .servicios.transcripcion import MAX_AUDIO_BYTES, FORMATOS, ErrorTranscripcion, transcribir_audio


@login_required
@require_POST
def transcribir_voz(request):
    if not puede_consultar(request.user, 'proyectos') or not obtener_configuracion('ia').habilitado:
        return JsonResponse({'error':'No tienes acceso al asistente de voz.'}, status=403)
    mime = request.content_type
    if mime not in FORMATOS:
        return JsonResponse({'error':'El formato de audio no es compatible.'}, status=415)
    try:
        if int(request.META.get('CONTENT_LENGTH') or 0) > MAX_AUDIO_BYTES:
            raise RequestDataTooBig
        audio = request.body
        if len(audio) > MAX_AUDIO_BYTES:
            raise RequestDataTooBig
    except (RequestDataTooBig, ValueError):
        return JsonResponse({'error':'El audio es demasiado grande. Graba una pregunta más corta.'}, status=413)
    cabecera_valida = {
        'audio/webm': audio.startswith(b'\x1a\x45\xdf\xa3'),
        'audio/ogg': audio.startswith(b'OggS'),
        'audio/mp4': audio[4:8] == b'ftyp',
        'audio/wav': audio.startswith(b'RIFF') and audio[8:12] == b'WAVE',
    }
    if len(audio) < 128 or not cabecera_valida[mime]:
        return JsonResponse({'error':'No recibimos una grabación válida. Vuelve a activar el micrófono.'}, status=400)
    limite = f'iic:voz:limite:{request.user.pk}'
    if cache.add(limite, 1, timeout=60):
        contador = 1
    else:
        try:
            contador = cache.incr(limite)
        except ValueError:
            cache.set(limite, 1, timeout=60)
            contador = 1
    ocupada = f'iic:voz:ocupada:{request.user.pk}'
    if contador > 12 or not cache.add(ocupada, True, timeout=40):
        return JsonResponse({'error':'Espera un momento antes de dictar otra pregunta.'}, status=429)
    try:
        texto = transcribir_audio(audio, mime)
    except ErrorTranscripcion as exc:
        return JsonResponse({'error':str(exc)}, status=503)
    finally:
        cache.delete(ocupada)
    if not texto:
        return JsonResponse({'error':'No se distinguió una voz clara. Acércate al micrófono y vuelve a intentarlo.'}, status=422)
    return JsonResponse({'texto':texto})
