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

## GitHub Actions: solo disparo manual

Los workflows `scrape-trigger`, `maintenance-analysis` y `maintenance-scoring` se
lanzan a mano desde la pestaña Actions. No llevan horario porque GitHub desactiva
los cron de un repositorio público tras 60 días sin actividad; así se paró la
automatización en octubre de 2026. El horario lo lleva Celery Beat.

## Neon gratuito

El plan gratuito limita la transferencia mensual y las horas de cómputo por
proyecto (<https://neon.com/docs/introduction/plans>). Para no agotarlo:

- las tareas se agrupan en cuatro turnos al día (`workers/celery_app.py`), de
  modo que la base se apaga entre turnos;
- valoración, matching y alertas piden solo las columnas que usan;
- no monitorizar `/health` cada pocos minutos: consulta la base y la despierta;
- con 1 GB en disco Neon rechaza las escrituras. Tras cada turno, `status.update_listings` mide
  lo ocupado y, si pasa de 600 MB (`DATABASE_MAX_MB`), borra anuncios enteros con su historial:
  primero los que ya no están activos y, dentro de cada grupo, los que hace más que no se ven.
  Nunca borra favoritos, vendidos ni históricos. Caben entre 60.000 y 75.000 coches. Si el registro del
  worker dice «Base llena», ya no caben ni los activos: buscar menos modelos por turno.
  El disco ocupa más que los datos porque PostgreSQL reutiliza los huecos pero no los devuelve;
  simulando 100 turnos llegó a ser 1,4 veces los datos, por eso son 600 y no 1.000. El resultado
  de la tarea dice cuánto hay en disco (`disk_mb`): si pasa de 950, bajar el límite.

Configura estos secretos del repositorio:

```text
CARBARGAINS_API_URL=https://api.tu-dominio.example
CARBARGAINS_INTERNAL_API_KEY=<la misma clave del servidor>
```

El endpoint debe estar detrás de HTTPS.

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

## Northflank: API y worker

Northflank ejecuta el backend. El plan gratuito admite dos servicios:

1. **API**: responde a la web.
2. **Worker**: busca coches, lee fichas, analiza fotos, valora y avisa. Lleva
   dentro el reloj (Beat), así que no hace falta un tercer servicio.

El worker usa el mismo repositorio, rama, Dockerfile y variables que la API, con
este `CMD override`:

```text
celery -A workers.celery_app worker --beat --schedule /tmp/celerybeat-schedule --purge --loglevel=info --concurrency=1 --without-heartbeat --without-gossip --without-mingle
```

Las tres últimas opciones y `polling_interval` (en `workers/celery_app.py`) son
necesarias para el plan gratuito de Upstash (500.000 comandos al mes): sin ellas
el worker gasta en reposo unos 3,9 millones.

Cada mensaje a la cola gasta unos 11 comandos, así que nada se encola por anuncio: las
búsquedas no envían mensajes, y las fichas y las fotos pendientes van en lotes. El 29 de
diciembre de 2026, con unos 10.000 mensajes al día, el cupo se agotó en cuatro días y el
worker se paró. Con lotes salen unos 95 mensajes por turno. El 31 de diciembre de 2026, medido
en local, el reposo gastaba 4,6 comandos por minuto; con `worker_enable_remote_control=False`,
1,6. Estimado: unos 7.000 comandos al día de los 16.000 que caben, sin confirmar aún en
producción. Por eso `celery inspect` y `celery control` no contestan. Si se agota, el registro
del worker
dice `max requests limit exceeded` y `/internal/worker-status` sale `"online": false`.

- Una sola instancia: con dos, cada tarea se programaría dos veces.
- `--purge` vacía la cola al arrancar. No se pierde trabajo: cada turno vuelve a
  buscar lo pendiente. Sin él, el worker empezaría por las tareas acumuladas
  mientras estuvo parado.
- `SCRAPER_SCHEDULER=celery`. Con `github`, Beat no lanzaría las búsquedas.

Variables necesarias: `DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`,
`INTERNAL_API_KEY`, `ENVIRONMENT`, `SCRAPER_SCHEDULER` y `CV_ENABLED`.

Antes de publicar una versión con migraciones nuevas, aplicarlas en Neon: la API y el worker
fallan si falta una columna. Orden: migración, API y worker, y por último la web. La última es
`f9b2c4d6e8a0` (avisos al móvil).

Los avisos al móvil (Web Push) no necesitan cuentas ni variables: la clave se crea sola en
la tabla `push_keys`. Salen en la ronda de alertas, uno por dispositivo como mucho, y no
gastan mensajes de Upstash. La ronda de la 1 h también avisa.

Turnos (hora de Madrid): búsqueda, fichas y fotos a las 0, 6, 12 y 18 h;
caducidad, limpieza por espacio, valoración y alertas a las 1, 7, 13 y 19 h.

Para comprobar que está vivo, abrir `/internal/worker-status` en la API: debe
decir `"online": true`. El worker anota ahí su última actividad (como mucho cada 5
minutos) y el resultado de la última búsqueda de cada portal; tras más de 6,5 horas
sin trabajar sale `"online": false`.

Por turno se leen hasta 1.500 fichas (`DETAILS_PER_RUN`), a una por segundo. Una ficha que
el portal da por borrada (404 o 410) deja el anuncio en `STALE` al momento.

Un anuncio que no se vuelve a ver en 7 días (`STATUS_UNSEEN_STALE_DAYS`) pasa a
`STALE` y deja de ofrecerse. No se marca `REMOVED`, porque las búsquedas por
modelo no recorren todo el portal.

## Entrar con Google (opcional, gratis)

1. En <https://console.cloud.google.com/auth/clients>, crear un cliente de tipo
   **Aplicación web**.
2. En **Orígenes de JavaScript autorizados**: la URL de la web
   (`https://car-bargains-frontend.vercel.app`) y, para probar en local, `http://localhost` y
   `http://localhost:3000`. No hacen falta URI de redirección ni el secreto del cliente.
3. Poner el ID de cliente en la variable `GOOGLE_CLIENT_ID` de la API en Northflank.

Con la variable, las cuentas nuevas solo se crean con Google: la aplicación no envía emails y
no podría comprobar de quién es una dirección. Las cuentas con contraseña siguen entrando; si su
dueño entra con Google (Gmail o Workspace), la cuenta pasa a ser solo de Google y caducan las
sesiones abiertas con la contraseña. Sin la variable, el botón no aparece y el registro con
contraseña queda abierto.

## Vercel: la web

`frontend/vercel.json` ejecuta la web en Londres (`lhr1`), junto a la API de Northflank. Por
defecto Vercel la ejecuta en Washington y cada visita cruzaba el Atlántico dos veces de más.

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

Un anuncio solo entra en «Solo oportunidades» cuando:

- tiene descripción de detalle guardada y analizada;
- no tiene problema textual explícito;
- no tiene daño visual confirmado;
- no está marcado para revisión manual;
- y deja un margen neto de al menos `MIN_NET_MARGIN` (500 €).

Los anuncios sin descripción permanecen visibles en histórico/detalle como
`unknown`, pero no se presentan como chollos.
