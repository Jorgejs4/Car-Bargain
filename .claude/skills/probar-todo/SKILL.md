---
name: probar-todo
description: Use when implementing, fixing or changing anything, and before saying it is done, committing, pushing or opening a PR.
---

# Probar todo lo que se implementa

Nada está hecho hasta que una prueba automática lo demuestra y se ha visto pasar.
Petición de Jorge: que sea obligatorio y gaste los menos tokens posibles.

## Pasos

1. **Prueba primero**: escribe la prueba del cambio y mírala fallar. Lógica: `backend/tests/`.
   Algo que el usuario ve o pulsa: un recorrido en `e2e/test_web.py`.
2. Implementa.
3. **Un solo comando**: `python scripts/verificar.py` (`--todo` antes de una entrega grande).
   Elige solo lo que hace falta y dice una línea por paso. No lances las herramientas una a una.
4. Si el cambio se ve, mira una captura: `scripts/agente/probar_app.py` deja un mosaico por dispositivo.
5. En la respuesta, separa lo **comprobado** (comando y resultado) de lo **no comprobado**
   (producción antes de publicar, móvil real, portales), y di qué le toca mirar a Jorge.
6. Tras publicar: `python scripts/agente/publicado.py` y `python scripts/agente/probar_app.py`.

## Excusas que no valen

| Excusa | Qué hacer |
| --- | --- |
| «Es un cambio pequeño» | `verificar.py` tarda pocos minutos y no gasta tokens mientras corre. |
| «Ya lo probé a mano» | Lo hecho a mano no protege el siguiente cambio: conviértelo en prueba. |
| «La CI ya lo dirá» | Ejecútalo antes de subir; cada vuelta de CI cuesta otra ronda de tokens. |
| «Esto no se puede probar» | Dilo con «Sin pruebas: motivo» en el commit, y avisa a Jorge. |
| «La prueba falla por otra cosa» | No la desactives ni la saltes: arregla la causa o avisa. |

## Lo que obliga sin depender de mí

La CI repite todo en cada PR, exige cobertura del 90 % en el backend y rechaza código sin
pruebas (`scripts/exigir_pruebas.py`). `produccion.yml` prueba la web publicada cada día.
