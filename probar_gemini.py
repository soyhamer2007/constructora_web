
import os
from dotenv import load_dotenv
from google import genai

# Cargar configuración del proyecto
load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")
MODELO = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

if not API_KEY:
    raise ValueError("No se encontró GEMINI_API_KEY en .env")

cliente = genai.Client(api_key=API_KEY)

try:
    print("Conectando con Gemini 3.8 Flash...")

    respuesta = cliente.interactions.create(
        model=MODELO,
        input=(
            "Eres el asistente inteligente de IIC INGENIEROS, "
            "una empresa dedicada a la gestión de construcción. "
            "Preséntate profesionalmente en español y explica "
            "brevemente cómo puedes ayudar."
        )
    )

    print("\nCONEXION EXITOSA")
    print("==============================")
    print(respuesta.output_text)
    print("==============================")

except Exception as error:
    print("\nERROR AL CONECTAR")
    print(type(error).__name__)
    print(str(error))

finally:
    cliente.close()
