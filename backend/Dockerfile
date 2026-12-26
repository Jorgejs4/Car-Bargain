# El modelo de fotos se prepara aparte: `onnx` no hace falta en el servidor.
FROM python:3.12-slim AS vision-model
ARG INSTALL_CV=true
COPY backend/scripts/download_vision_model.py backend/scripts/split_vision_model.py /tmp/
RUN mkdir -p /cv_model && if [ "$INSTALL_CV" = "true" ]; then \
      pip install --no-cache-dir onnx==1.24.0 && \
      python /tmp/download_vision_model.py /cv_model/clip-vit-b32-int8.onnx && \
      python /tmp/split_vision_model.py /cv_model/clip-vit-b32-int8.onnx; \
    fi

FROM python:3.12-slim

ARG INSTALL_CV=true

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt /tmp/requirements.txt
COPY backend/requirements-cv.txt /tmp/requirements-cv.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

RUN if [ "$INSTALL_CV" = "true" ]; then \
      pip install --no-cache-dir -r /tmp/requirements-cv.txt; \
    fi
# El disco del servidor gratuito es de 1 GB: las fotos se borran tras analizarlas.
ENV CV_KEEP_PHOTOS=false

COPY backend /app
COPY --from=vision-model /cv_model /app/cv_model
# Reafirma el paquete de scrapers para los procesos Celery, que lo importan
# como paquete raíz (`from scrapers...`) igual que la API en desarrollo.
COPY backend/scrapers /app/scrapers

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
