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

COPY backend/scripts/download_vision_model.py /tmp/download_vision_model.py
RUN if [ "$INSTALL_CV" = "true" ]; then \
      pip install --no-cache-dir -r /tmp/requirements-cv.txt && \
      python /tmp/download_vision_model.py /app/cv_model/clip-vit-b32-int8.onnx; \
    fi
# El disco del servidor gratuito es de 1 GB: las fotos se borran tras analizarlas.
ENV CV_KEEP_PHOTOS=false

COPY backend /app
# Reafirma el paquete de scrapers para los procesos Celery, que lo importan
# como paquete raíz (`from scrapers...`) igual que la API en desarrollo.
COPY backend/scrapers /app/scrapers

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
