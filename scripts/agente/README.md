# Herramientas del agente

Para que Claude gaste pocos tokens en lo que repite: el script navega, espera y
comprueba; el modelo solo lee el resumen. Requisito: `pip install playwright pillow`
(en el contenedor Chromium ya está; no ejecutar `playwright install`).

| En vez de… | Ejecutar |
| --- | --- |
| Esperar despliegues y mirar web y API | `python scripts/agente/publicado.py [sha]` |
| Revisión diaria de producción | `python scripts/agente/revision.py` (más la consulta que imprime, en Neon) |
| Prueba diaria como usuario | `python scripts/agente/probar_app.py` y mirar los dos mosaicos |
| Comprobar un cambio antes de subirlo | `python scripts/verificar.py` |
| Leer webs con el navegador | `python scripts/agente/ver.py URL... [--sel CSS] [--foto]` |

## Reglas

- Si algo se repite dos veces, convertirlo en script aquí antes de la tercera.
- Los scripts informan de fallos y medidas; no sustituyen el juicio: mirar los mosaicos y,
  si hay algo raro, la captura suelta o el navegador.
- Lo que no cubren (sesión iniciada, fotos de portales, móvil real) sigue haciéndose a mano.
- En el navegador integrado del portátil: leer texto (`get_page_text`, `find`) antes que
  capturar, y agrupar pasos con `browser_batch`.
