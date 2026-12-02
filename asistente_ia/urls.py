from django.urls import path

from .views import chat_ia
from .voz_views import transcribir_voz



urlpatterns = [
    path('voz/transcribir/', transcribir_voz, name='transcribir_voz_ia'),

    path(
        "chat/",
        chat_ia,
        name="chat_ia"
    ),

]
