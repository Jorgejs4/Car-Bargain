# Despliegue gratuito y scraping periódico

## Recomendación

La opción principal debe ser una VM Oracle Cloud Always Free ejecutando
Docker Compose. El proyecto ya tiene la arquitectura adecuada para ello:

```text
Celery beat → Redis → workers Celery → scrapers → PostgreSQL
                                      └→ análisis texto/CV
```

En producción se deja un único proceso `celery beat` y al menos un worker. El
beat ya contiene las frecuencias del scraper y de los análisis; no hace falta
que GitHub Actions mantenga un proceso vivo.

GitHub Actions se usa para CI, despliegues y, opcionalmente, para disparar la
API. No es un buen lugar para alojar PostgreSQL/Redis: cada job es efímero, la
IP del runner puede ser bloqueada por Akamai y los cron de GitHub pueden
retrasarse.

## GitHub Actions opcional

`.github/workflows/scrape-trigger.yml` está en pausa. Al reactivarlo, usar el
horario de cuatro veces al día que indica el propio fichero. Lanza:

- `autoscout24`;
- `coches-net`;
- `mobile-de`.

AutoScout24 usa una página por búsqueda: ya son 5 modelos en 8 países por turno.
Antes de aumentar páginas o modelos, comprobar en los logs que no hay bloqueos.
Los anuncios ya conocidos solo generan un snapshot nuevo si algo ha cambiado.

## Neon gratuito

El plan gratuito limita la transferencia mensual y las horas de cómputo por
proyecto (<https://neon.com/docs/introduction/plans>). Para no agotarlo:

- las tareas se agrupan en cuatro turnos al día (`workers/celery_app.py`), de
  modo que la base se apaga entre turnos;
- valoración, matching y alertas piden solo las columnas que usan;
- no monitorizar `/health` cada pocos minutos: consulta la base y la despierta.

Configura estos secretos del repositorio:

```text
CARBARGAINS_API_URL=https://api.tu-dominio.example
CARBARGAINS_INTERNAL_API_KEY=<la misma clave del servidor>
```

El endpoint debe estar detrás de HTTPS. Si se usa este workflow, no se debe
mantener además un beat con esos mismos tres scrapers, porque se duplicarían
las ejecuciones. Para producción recomendamos beat en Oracle y dejar este
workflow solo como disparo manual o contingencia.

## Oracle Cloud

1. Crear una instancia Always Free y abrir únicamente `80/443` en el firewall.
2. Instalar Docker y clonar el repositorio.
3. Copiar `.env.example` a `.env` y configurar PostgreSQL, Redis, `SECRET_KEY`,
   `INTERNAL_API_KEY`, SMTP y, si hace falta, `SCRAPER_PROXY`.
4. Aplicar migraciones:

   ```powershell
   backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
   ```

5. Arrancar API, worker y beat como servicios supervisados por Docker Compose
   o systemd. No ejecutar dos beats.
6. Poner Nginx o Caddy delante de la API con HTTPS y limitar `/internal/*` por
   IP y por `X-Internal-Key`.

El `docker-compose.yml` actual es de desarrollo y solo levanta PostgreSQL y
Redis; queda como trabajo de despliegue crear el Compose de producción con
API, worker, beat, reverse proxy, backups y volúmenes persistentes.

## Northflank: API, Worker y Beat

En Northflank hay que crear dos servicios adicionales dentro del mismo
proyecto, reutilizando el mismo repositorio, rama, Dockerfile, región y
variables que la API.

### Servicio Worker

En `CMD override` configurar:

```text
celery -A workers.celery_app worker --loglevel=info --concurrency=1
```

### Servicio Beat

En `CMD override` configurar:

```text
celery -A workers.celery_app beat --loglevel=info
```

El Worker consume las tareas de Redis. Beat publica periódicamente las tareas:
búsqueda de anuncios, lectura de fichas, análisis de imágenes, valoración (que
incluye la importación) y alertas.

Ambos servicios necesitan al menos `DATABASE_URL`, `REDIS_URL`,
`SECRET_KEY`, `INTERNAL_API_KEY`, `ENVIRONMENT`, `SCRAPER_SCHEDULER` y
`CV_ENABLED`, con los mismos valores que la API. Si GitHub Actions dispara
los scrapers, establece `SCRAPER_SCHEDULER=github` para que Beat no duplique
esas tres tareas; Beat seguirá ejecutando el resto del pipeline.

Primero se debe arrancar el Worker y comprobar en sus logs que registra las
tareas. Después se arranca Beat y se comprueba que publica las tareas de cada
turno (0, 6, 12 y 18 h; valoración y alertas, una hora después). No debe existir más de un Beat para el mismo Redis.

## Análisis de texto sin coste

El filtro de seguridad usa un analizador local `lexicon-v3` y no envía
descripciones a terceros. Detecta averías, accidentes, daños de carrocería,
óxido, repintado, problemas mecánicos/cambio, falta de documentación,
vehículos no circulables y anuncios para piezas/exportación en ES, DE, FR, IT,
NL y EN.

Esto es preferible como primera barrera a una API LLM gratuita: no tiene cuota,
latencia ni fuga de datos y es reproducible. Un proveedor local como Ollama se
puede añadir después para enriquecer `highlights`, pero nunca debe ser el
único filtro de seguridad.

Un anuncio solo entra en la portada de chollos o en `Importar` cuando:

- tiene descripción de detalle guardada y analizada;
- no tiene problema textual explícito;
- no tiene daño visual confirmado;
- no está marcado para revisión manual;
- y supera el margen del motor correspondiente.

Los anuncios sin descripción permanecen visibles en histórico/detalle como
`unknown`, pero no se presentan como chollos.
