import pandas as pd
import joblib

from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import accuracy_score


# ==========================
# CARGAR DATASET
# ==========================

datos = pd.read_csv(
    "asistente_ia/dataset/proyectos_riesgo.csv"
)


print("Datos cargados:")
print(datos.head())


# ==========================
# VARIABLES DE ENTRADA
# ==========================

X = datos[
    [
        "avance",
        "retrasos",
        "gasto",
        "dias"
    ]
]


y = datos["riesgo"]


# ==========================
# CONVERTIR TEXTO A NUMERO
# ==========================

encoder = LabelEncoder()

y = encoder.fit_transform(y)


# ==========================
# DIVIDIR DATOS
# ==========================

X_train, X_test, y_train, y_test = train_test_split(

    X,
    y,
    test_size=0.2,
    random_state=42

)


# ==========================
# CREAR MODELO IA
# ==========================

modelo = RandomForestClassifier(

    n_estimators=100,

    random_state=42

)


# ==========================
# ENTRENAMIENTO
# ==========================

modelo.fit(

    X_train,

    y_train

)


# ==========================
# VALIDACION
# ==========================

predicciones = modelo.predict(
    X_test
)


precision = accuracy_score(

    y_test,

    predicciones

)


print(
    "Precisión del modelo:",
    precision
)


# ==========================
# GUARDAR MODELO
# ==========================

joblib.dump(

    modelo,

    "asistente_ia/modelos_ia/modelo_riesgo.pkl"

)


joblib.dump(

    encoder,

    "asistente_ia/modelos_ia/encoder_riesgo.pkl"

)


print(
    "Modelo de riesgo entrenado correctamente"
)