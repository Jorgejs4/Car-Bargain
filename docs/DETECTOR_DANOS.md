# Detector de daños en fotos: medición (26-12-2026)

## Primer examen: detectores genéricos

Examen con 200 anuncios alemanes baratos de AutoScout24 (2017 en adelante, 10 modelos),
etiquetados a ojo: 16 con daños visibles, 7 leves o dudosos (fuera del recuento) y 177 sanos.

| Detector | Dañados encontrados | Falsas alarmas |
|---|---|---|
| CLIP sin entrenar, dos fotos con daño | 8 de 16 | 1 de 177 |
| Sin entrenar, versión ligera (ONNX de 8 bits), dos fotos | 8 de 16 | 3 de 177 |
| Sin entrenar, una sola foto | 10 de 16 | 13 de 177 |
| Entrenado con colecciones públicas, una sola foto | 11 de 16 | 9 de 177 |

En 460 anuncios corrientes, sin revisar a ojo, la regla de dos fotos avisa en 4 (versión
completa) y 7 (ligera).

- Ese entrenado usa CLIP y una regresión logística sobre 2.300 fotos de
  `DrBimmer/comprehensive-car-damage`, 814 de `DrBimmer/car-parts-and-damage-dataset`
  (ambas MIT; en la segunda, los daños están en la carpeta `Car parts dataset`) y 2.710 de
  anuncios. Su configuración se eligió con los 100 primeros coches, así que su resultado
  ahí es optimista: en los otros 100 tuvo 7 falsas alarmas entre 87.
- Con las fotos de esas colecciones acierta casi siempre, pero no se traslada a los
  anuncios: sin anuncios en el entrenamiento marca una de cada tres fotos normales.

## Primer detector entrenado con anuncios reales

Una regresión logística sobre los vectores
CLIP, entrenada con 679 fotos de anuncios etiquetadas a ojo (`backend/scripts/damage_labels.json`)
y 12.000 sin mirar, que casi siempre son sanas.

**Examen.** Entrenado con la mitad de los coches y umbral fijado antes de mirar, sobre los
otros 2.110, etiquetando a ciegas las fotos más sospechosas de ambos detectores:

| Detector | Con daño claro | Falsas alarmas |
|---|---|---|
| Sin entrenar, 0,80 en dos fotos | 9 de 20 | unas 60 |
| Entrenado, una foto | 12 de 20 | 8 |

**Versión final**, entrenada con las etiquetas de los dos grupos y medida con validación
cruzada (4.160 coches, 39 con daño claro; ningún coche lo puntúa un modelo que lo haya visto):

| Detector | Con daño claro | Falsas alarmas |
|---|---|---|
| Sin entrenar, 0,80 en dos fotos | 18 de 39 | 106 |
| Entrenado, 0,6 | 29 de 39 | 16 |
| **Entrenado, 0,5** | **30 de 39** | **29** |
| Entrenado, 0,4 | 32 de 39 | 40 |

Límites: son pocos dañados, así que cada cifra baila unos coches. Los 39 salieron de las
fotos que alguno de los detectores veía sospechosas; un golpe que no vea ninguno no está
contado. En 90 coches al azar de los demás no apareció ninguno.

## Detector actual: roces y choques (28-12-2026)

Los 39 dañados de arriba son casi todos roces. Para ver qué pasaba con los choques se
reunieron 1.066 coches que AutoScout24 da por siniestrados (`ustate=A`) y se etiquetaron a
ojo 1.198 fotos al azar de 600: 312 con daño claro, 108 dudosas y 778 sin daño a la vista.
El detector anterior solo avisaba en el 17 % de las que tenían daño.

- Dar por dañados a todos los siniestrados, sin mirar las fotos, lo empeora: la mayoría de sus
  fotos no enseña el golpe.
- Un solo detector con todas las etiquetas ve los choques y pierde los roces.
- Se usan **dos**, uno para cada cosa, y vale el que esté más seguro. El tipo de daño lo siguen
  poniendo las descripciones.

Validación cruzada, una foto con 0,5:

| Detector | Con daño claro | Falsas alarmas | Fotos de siniestrados con daño | Sin daño |
|---|---|---|---|---|
| Anterior | 30 de 39 | 29 | 17 % | 1 % |
| **Actual (en uso)** | **30 de 39** | **24** | **49 %** | **2 %** |

**Examen con coches nuevos**: 4.622 que ninguno había visto. Se etiquetaron a ciegas los 60 más
sospechosos de cada uno, mezclados con 40 al azar:

| Detector | Daño claro | Dudosos | Sanos |
|---|---|---|---|
| Anterior | 16 | 18 | 26 |
| **Actual** | **18** | 19 | 23 |

Entre los que solo avisa el actual hay dos coches destrozados. En los 40 al azar no
había ningún daño claro. Límites: las etiquetas las puso Claude, no un perito; los pesos que
se restan a cada detector se eligieron con la validación cruzada, no con el examen.

Para repetirlo: `backend/scripts/train_damage_detector.py`, con la carpeta de
`train_photo_value.py` y la de siniestrados. El interior sigue sin entrenar, con 0,65 en dos
fotos.

## Cómo funciona en la aplicación

- Se usa la versión ligera de CLIP. En carrocería basta una foto; en el interior hacen
  falta dos: con una sola saltaba en 57 de los 460 anuncios corrientes; con dos, en uno.
- Es un aviso: no cambia el valor del coche (para eso está la nota de las fotos, en
  `MODELOS_DE_MERCADO.md`). Saca al coche de «Solo oportunidades».
- Se le escapan al menos uno de cada cuatro coches con roces y la mitad de las fotos de choques: sin aviso no significa en buen estado.
- El worker mira hasta 16 fotos por coche en miniatura de 480×360, el tamaño medido, y
  las borra al terminar. Al cambiar el detector los activos se vuelven a mirar, detrás de los
  que aún no tienen nota de fotos. Van en la última prioridad de la cola para no retrasar el resto.
- El modelo (91 MB) se descarga de una versión de GitHub al construir la imagen, con
  comprobación de SHA256. En el PC: `python backend/scripts/download_vision_model.py`.
- Al construir la imagen, `split_vision_model.py` separa los pesos en un `.bin` que se lee
  directamente del disco: unos 85 MB menos de memoria fija, mismo resultado y un 13 % más de
  tiempo por foto.
- Se enciende con `CV_ENABLED=true` en el worker.

## Memoria del worker

El servidor da 512 MB para el proceso principal, el reloj y el que hace las tareas. Tras cada
tarea se devuelve la memoria libre al sistema (`workers/memory.py`), los precios se guardan por
bloques y Celery renueva el proceso si se pasa del límite de `celery_app.py`.

Pico en Docker con 512 MB, 12.000 anuncios y dos medidas de cada uno (guardar 928 anuncios,
fotos y precios, tres veces):

| Versión | Pico |
|---|---|
| Anterior | 464 y 473 MB |
| Actual | 309 y 348 MB |
