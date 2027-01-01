# Pruebas de la web de principio a fin

API y web en local con una base sembrada (`carbargains_e2e`); no tocan producción.
Se lanzan con `python scripts/verificar.py` o, sueltas:

```
pip install -r e2e/requirements.txt && playwright install chromium   # una vez
python -m pytest e2e -q
```

Necesitan PostgreSQL y Redis en marcha (los de `docker-compose.yml` sirven) y `npm ci` en `frontend/`.
