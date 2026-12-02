"""Respaldo conversacional de IIC cuando la generación no está disponible."""

VARIANTES = {
    "saludo": (
        "¡Hola! Soy el asistente de IIC INGENIEROS. Listo para ponernos manos a la obra contigo. 😊",
        "¡Hola de nuevo! Las buenas obras empiezan con una buena conversación. ¿Qué tienes en mente?",
        "¡Hola! Aquí seguimos, con las ideas listas para construir algo bueno. ¿Cómo va tu día? 😊",
        "¡Qué tal! Listo para echarte una mano, desde una duda hasta el seguimiento de tu obra.",
        "¡Buenas! Pongámosle buenos cimientos a esa idea que traes. Te leo. 😊",
    ),
    "bienestar": (
        "¡Bien por aquí, listo para ayudarte! Con casco imaginario y ganas de poner las ideas en orden. 😊 ¿Cómo va tu día?",
        "¡Listo para ponernos manos a la obra! Podemos resolver una duda o hacer una pausa para conversar.",
        "Aquí, preparado para ayudarte a que las dudas no se conviertan en muros. 😊 ¿Qué tal tú?",
        "¡Todo listo por este lado! Tú traes la idea y le damos estructura juntos.",
    ),
    "actividad": (
        "Estoy aquí para ayudarte a ordenar tus ideas y consultar la información de tus obras. Tú marcas el siguiente paso. 😊",
        "Esperando tu próxima idea, con el plano de la conversación abierto. ¿Qué te gustaría construir hoy?",
        "Poniendo mi parte en esta conversación: aclarar dudas, conectar ideas y ayudarte con tus proyectos.",
    ),
    "gracias": (
        "¡Con gusto! Una duda menos y un paso más en la obra. 😊",
        "¡Para eso estamos! Las buenas ideas también se construyen en equipo.",
        "¡De nada! Seguimos poniendo buenos cimientos a lo que necesites. 😊",
    ),
    "despedida": (
        "¡Hasta pronto! Que tu día avance sobre buenos cimientos. 😊",
        "¡Nos vemos! Que vaya bien la jornada y seguimos con la obra cuando vuelvas.",
        "¡Cuídate! Dejamos los planos de esta conversación listos para continuar.",
    ),
    "risa": (
        "¡Ese sí levantó el ánimo sin necesidad de grúa! 😄",
        "Un poco de humor también ayuda a que la jornada tenga buenos cimientos. 😊",
        "¡Otra sonrisa para el equipo de obra! 😄",
    ),
    "chiste": (
        "¿Por qué el ladrillo llegó tranquilo a la reunión? Porque sabía que era parte de algo sólido. 😄",
        "Un plano le dijo a otro: «Nos vemos en la obra… ¡pero no te salgas de la línea!». 😄",
        "¿Qué hace una regla cuando tiene una duda? ¡La mide dos veces! 😄",
        "El cemento pidió un descanso: decía que necesitaba tiempo para endurecer su carácter. 😄",
        "¿Por qué la grúa nunca se desanima? ¡Porque siempre encuentra cómo levantar las cosas! 😄",
        "El arquitecto llegó tarde a la fiesta: todavía estaba diseñando su entrada. 😄",
    ),
    "piropo": (
        "Podrías decirle: «Tu sonrisa tiene algo de arquitecta: le cambia el diseño a mi día». 😊",
        "Prueba con este: «Si mi día fuera un plano, el mejor espacio sería el que comparto contigo».",
        "Uno con buenos cimientos: «Me gustaría construir contigo algo bonito, empezando por una buena conversación». 😊",
        "Podrías decirle: «No necesito un rascacielos para tocar el cielo; me basta con verte sonreír».",
        "Aquí va otro: «Entre tantos planos, mi idea favorita es invitarte a un café». 😊",
        "Prueba con este: «Tu forma de ser tiene buenos cimientos: cuanto más te conozco, más me gusta».",
    ),
    "motivacion": (
        "Una gran obra empieza con un primer paso. Elige una tarea pequeña y avancemos con ella; ese progreso también cuenta. 💪",
        "No hace falta levantar todo el edificio hoy. Pongamos bien el siguiente ladrillo y sigamos desde ahí.",
        "Si el plano parece enorme, mira sólo la próxima etapa. ¿Qué paso pequeño puedes dar ahora?",
    ),
    "preocupacion": (
        "Gracias por contármelo. Podemos poner las cosas en orden, como cuando revisamos un plano por partes. ¿Qué es lo que más te preocupa?",
        "Vamos con calma; no hace falta resolver toda la obra de una vez. Cuéntame cuál es el punto que más te está costando.",
        "Te leo. Empecemos por la preocupación principal y construyamos un siguiente paso que sí puedas manejar.",
    ),
    "dudas": (
        "Las dudas se aclaran como un buen plano: paso a paso. ¿Qué parte te gustaría entender primero?",
        "Vamos a darle estructura a esa duda. Cuéntame qué entiendes hasta ahora y dónde te pierdes.",
    ),
    "cansancio": (
        "Podemos bajar el ritmo y centrarnos en un solo pendiente, como trabajar una etapa de la obra a la vez. ¿Cuál necesitas resolver primero?",
        "Vamos a lo esencial y sin apuro. Dime qué necesitas y lo ordenamos en un paso sencillo.",
    ),
    "confianza": (
        "¡Puedes preguntarla! Las ideas raras también pueden tener buenos cimientos. La pensamos con lógica y buen humor. 😊",
        "¡Adelante! A veces una pregunta inesperada abre una puerta interesante. Veamos qué podemos construir con ella.",
    ),
    "reformular": (
        "Creo que ese mensaje llegó con los ladrillos un poco mezclados. 😊 ¿Me lo cuentas con otras palabras?",
        "Me falta una pieza del plano para entenderte. ¿Puedes darme un poco más de contexto?",
    ),
    "correccion": (
        "Vamos a corregir el plano de esa respuesta. Dime qué esperabas y lo intentamos con más claridad.",
        "Podemos enfocarlo de otra forma. ¿Qué parte de mi respuesta no te sirvió?",
    ),
}
