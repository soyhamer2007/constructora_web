"""Entrenamiento manual de intenciones genéricas, sin consultar proyectos del ERP."""

import json
from pathlib import Path


BASE_IA = Path(__file__).resolve().parents[1]


def validar_dataset(datos, minimo_ejemplos=50):
    """Rechaza etiquetas contradictorias y bancos insuficientes antes de entrenar."""
    import re
    import unicodedata

    if not isinstance(datos, list) or not datos:
        raise ValueError("El banco debe contener una lista no vacía de intenciones.")
    etiquetas, ejemplos = set(), {}
    for grupo in datos:
        if not isinstance(grupo, dict):
            raise ValueError("Cada intención debe ser un objeto con preguntas.")
        etiqueta, preguntas = grupo.get("intencion"), grupo.get("preguntas")
        if not isinstance(etiqueta, str) or not etiqueta.strip() or etiqueta in etiquetas:
            raise ValueError("Las etiquetas de intención deben ser únicas y no vacías.")
        etiquetas.add(etiqueta)
        if not isinstance(preguntas, list):
            raise ValueError(f"{etiqueta}: preguntas debe ser una lista.")
        unicas = set()
        for pregunta in preguntas:
            if not isinstance(pregunta, str) or not pregunta.strip():
                raise ValueError(f"{etiqueta}: existe una pregunta vacía o inválida.")
            clave = unicodedata.normalize("NFKD", pregunta.lower())
            clave = "".join(letra for letra in clave if not unicodedata.combining(letra))
            clave = " ".join(re.sub(r"[^\w\s]", " ", clave).split())
            if not clave or clave in unicas:
                raise ValueError(f"{etiqueta}: pregunta vacía o duplicada: {pregunta!r}.")
            if clave in ejemplos:
                raise ValueError(f"Pregunta contradictoria en {etiqueta} y {ejemplos[clave]}: {pregunta!r}.")
            unicas.add(clave)
            ejemplos[clave] = etiqueta
        if len(unicas) < minimo_ejemplos:
            raise ValueError(f"{etiqueta}: se requieren al menos {minimo_ejemplos} preguntas diferentes.")


def _crear_modelos():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.naive_bayes import MultinomialNB
    from sklearn.pipeline import FeatureUnion

    # Palabras capturan paráfrasis; caracteres toleran errores como «porcentje».
    # Los artefactos conservan transform/predict para instalaciones anteriores.
    vectorizador = FeatureUnion(
        [
            ("palabras", TfidfVectorizer(
                lowercase=True, strip_accents="unicode", ngram_range=(1, 2),
                min_df=1, sublinear_tf=True,
            )),
            ("caracteres", TfidfVectorizer(
                lowercase=True, strip_accents="unicode", analyzer="char_wb",
                ngram_range=(3, 5), min_df=2, sublinear_tf=True,
            )),
        ],
        transformer_weights={"palabras": 1.0, "caracteres": 0.6},
    )
    return MultinomialNB(alpha=0.3), vectorizador


def _leer_banco(dataset=None):
    dataset = Path(dataset) if dataset is not None else BASE_IA / "dataset" / "intenciones.json"
    with dataset.open(encoding="utf-8") as archivo:
        datos = json.load(archivo)
    validar_dataset(datos)
    pares = [(pregunta, grupo["intencion"]) for grupo in datos for pregunta in grupo["preguntas"]]
    return zip(*pares)


def entrenar_modelo(dataset=None, directorio_salida=None):
    """Entrena explícitamente; nunca se ejecuta al atender una consulta del chat."""
    import joblib

    salida = (Path(directorio_salida) if directorio_salida is not None
              else BASE_IA / "modelos_ia" / "conversacional")
    preguntas, intenciones = _leer_banco(dataset)
    modelo, vectorizador = _crear_modelos()
    vectores = vectorizador.fit_transform(preguntas)
    modelo.fit(vectores, intenciones)

    salida.mkdir(parents=True, exist_ok=True)
    joblib.dump(modelo, salida / "modelo_intencion.pkl")
    joblib.dump(vectorizador, salida / "vectorizador.pkl")
    return modelo, vectorizador


def evaluar_modelo(dataset=None, semilla=42):
    """Holdout estratificado 80/20: ajusta vocabulario y ML sólo con entrenamiento.

    Evalúa el modelo estadístico sin reglas. El banco es sintético y esta métrica
    no reemplaza la validación con conversaciones reales anonimizadas.
    """
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import train_test_split

    preguntas, intenciones = _leer_banco(dataset)
    x_train, x_test, y_train, y_test = train_test_split(
        preguntas, intenciones, test_size=0.2, random_state=semilla, stratify=intenciones,
    )
    modelo, vectorizador = _crear_modelos()
    modelo.fit(vectorizador.fit_transform(x_train), y_train)
    predicciones = modelo.predict(vectorizador.transform(x_test))
    return {
        "semilla": semilla,
        "entrenamiento": len(x_train),
        "validacion": len(x_test),
        "intenciones": len(modelo.classes_),
        "accuracy": round(float(accuracy_score(y_test, predicciones)), 4),
        "f1_macro": round(float(f1_score(y_test, predicciones, average="macro")), 4),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluar", action="store_true", help="Validar con holdout 80/20 sin escribir modelos.")
    parser.add_argument("--dataset", help="Banco JSON de entrenamiento.")
    parser.add_argument("--salida", help="Directorio para los dos artefactos de intención.")
    args = parser.parse_args()
    if args.evaluar:
        print(json.dumps(evaluar_modelo(args.dataset), ensure_ascii=False, indent=2))
    else:
        modelo, _ = entrenar_modelo(args.dataset, args.salida)
        print(f"Modelo NLP entrenado correctamente: {len(modelo.classes_)} intenciones.")
