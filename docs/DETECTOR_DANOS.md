# Detector de daños en fotos: medición (26-12-2026)

Examen con 200 anuncios alemanes baratos de AutoScout24 (2017 en adelante, 10 modelos),
etiquetados a ojo: 16 con daños visibles, 7 leves o dudosos (fuera del recuento) y 177 sanos.

| Detector | Dañados encontrados | Falsas alarmas |
|---|---|---|
| Actual (CLIP sin entrenar), dos fotos con daño | 8 de 16 | 1 de 177 |
| Actual, versión ligera (ONNX de 8 bits), dos fotos | 8 de 16 | 3 de 177 |
| Actual, una sola foto | 10 de 16 | 13 de 177 |
| Entrenado, una sola foto | 11 de 16 | 9 de 177 |

En 460 anuncios corrientes, sin revisar a ojo, la regla de dos fotos avisa en 4 (versión
completa) y 7 (ligera).

- El entrenado usa CLIP y una regresión logística sobre 2.300 fotos de
  `DrBimmer/comprehensive-car-damage`, 814 de `DrBimmer/car-parts-and-damage-dataset`
  (ambas MIT; en la segunda, los daños están en la carpeta `Car parts dataset`) y 2.710 de
  anuncios. Su configuración se eligió con los 100 primeros coches, así que su resultado
  ahí es optimista: en los otros 100 tuvo 7 falsas alarmas entre 87.
- Con las fotos de esas colecciones acierta casi siempre, pero no se traslada a los
  anuncios: sin anuncios en el entrenamiento marca una de cada tres fotos normales.
- Para mejorar hacen falta fotos etiquetadas de anuncios europeos golpeados.

## Umbral de carrocería

Con probabilidad mínima 0,65, de 52 coches avisados en producción 40 eran falsas alarmas:
tiradores, enganches, neumáticos y paneles interiores vistos de cerca. Se subió a 0,80 y se
comprobó en 606 coches nunca analizados, etiquetando a ciegas los avisados:

| Umbral | Daño claro | Dudosos | Falsas alarmas |
|---|---|---|---|
| 0,65 | 5 | 5 | 23 |
| 0,80 | 5 | 5 | 11 |
| 0,85 | 3 | 4 | 7 |

El interior sigue en 0,65: no se ha medido otro valor.

## Cómo funciona en la aplicación

- Se usa la versión ligera con la regla de dos fotos, también para el interior: con una
  sola saltaba en 57 de los 460 anuncios corrientes; con dos, en uno.
- Es un aviso: no cambia el valor del coche (para eso está la nota de las fotos, en
  `MODELOS_DE_MERCADO.md`). Saca al coche de «Solo oportunidades».
- Se le escapa la mitad de los coches dañados: sin aviso no significa en buen estado.
- El worker mira hasta 16 fotos por coche en miniatura de 480×360, el tamaño medido, y
  las borra al terminar. Van en la última prioridad de la cola para no retrasar el resto.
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
