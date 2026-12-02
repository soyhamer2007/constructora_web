"""Public informational documents; no data mutations or application queries."""
from django.shortcuts import render
from django.conf import settings


def _legal_context(request):
    return {
        'legal_public': not request.user.is_authenticated,
        'legal_entity_name': settings.LEGAL_ENTITY_NAME,
        'legal_contact_email': settings.LEGAL_CONTACT_EMAIL,
    }


def politica_privacidad(request):
    return render(request, 'legal/politica_privacidad.html', _legal_context(request))


def terminos_condiciones(request):
    return render(request, 'legal/terminos_condiciones.html', _legal_context(request))
