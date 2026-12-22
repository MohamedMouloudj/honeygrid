# HoneyGrid backend

Django 6.1 and Django REST framework. It stores the login attempts captured by the Go sensors, exposes them through a documented API, and shows a dashboard. Events arrive three ways: a JSONL file import, an HTTP ingest endpoint, or a RabbitMQ consumer. All three use the same code to clean the data and ignore duplicates.

## Run it

With Docker (from the repo root, where `docker-compose.yml` lives):

```bash
cp .env.example .env                  # then edit the secrets
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

Without Docker (SQLite, no broker):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=1
python manage.py migrate && python manage.py createsuperuser
python manage.py runserver
```

Import the logs you copied from the sensors (safe to repeat):

```bash
docker compose run --rm -v "$PWD:/data" web python manage.py import_events /data/sensor1-events.jsonl
```

Run the tests: `DJANGO_DEBUG=1 python manage.py test`

## Where things are

| URL | What |
|---|---|
| `/` | Dashboard (login required) |
| `/api/docs/` | Swagger UI, generated from the code (login required) |
| `/api/redoc/` | ReDoc view of the same spec |
| `/api/schema/` | The raw OpenAPI 3 file. Save it with `python manage.py spectacular --file schema.yml` |
| `/admin/` | Django admin, events are read-only |
| `localhost:15672` | RabbitMQ management UI |

## API

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /api/ingest/` | `X-Sensor-Key` header | Send one event or an array of up to 1000. Idempotent. |
| `GET /api/events/` | session or token | List newest first. Filters: `sensor_id`, `src_ip`, `username`, `method`, `time_after`, `time_before`, plus `search` and `page_size`. Cursor pagination. |
| `GET /api/events/{id}/` | session or token | One event |
| `GET /api/stats/?hours=72` | session or token | Totals, top IPs, usernames, passwords, sensors and an hourly timeline. Cached for 60 seconds. |
| `GET /api/health/` | none | Liveness and database check, used by Docker |
| `POST /api/token/` | none, 10 per minute | Exchange username and password for an API token |

Use a token with `curl -H "Authorization: Token <key>" http://localhost:8000/api/stats/`.

## Files

| File | Role |
|---|---|
| `manage.py` | Django's command line entry point |
| `requirements.txt` | Pinned dependencies |
| `Dockerfile` | Slim Python image, runs as a non-root user, collects static files at build time |
| `honeygrid/settings.py` | All settings. Reads environment variables, refuses to start in production without a secret key, enables HTTPS hardening when `DJANGO_HTTPS=1` |
| `honeygrid/urls.py` | Top-level routes, including the OpenAPI schema and both doc UIs |
| `honeygrid/wsgi.py`, `asgi.py` | Entry points for gunicorn or uvicorn |
| `accounts/models.py` | Custom `User` model, empty for now so it can grow without a painful migration |
| `accounts/views.py` | Token login view with a rate limit |
| `accounts/templates/registration/login.html` | The login page |
| `events/models.py` | The `Event` model. `build()` and `from_dict()` clean hostile input and compute the dedupe hash |
| `events/services.py` | `store_message()`: parse one broker message and store it |
| `events/serializers.py` | Read serializer, ingest serializer (keeps whitespace and NUL bytes), stats shapes |
| `events/views.py` | Ingest, events list, stats and health endpoints, with OpenAPI annotations |
| `events/permissions.py` | `IsSensor`: constant-time check of the sensor key |
| `events/filters.py` | Query string filters. The IP filter validates before it reaches PostgreSQL |
| `events/pagination.py` | Cursor pagination |
| `events/stats.py` | The aggregate queries and their cache |
| `events/urls.py` | API routes |
| `events/web.py` and `templates/events/dashboard.html` | The dashboard. It calls `/api/stats/` and writes values with `textContent`, so attacker-controlled strings cannot run as HTML |
| `events/consumer.py` | RabbitMQ topology, per-message callback and reconnect loop |
| `events/management/commands/import_events.py` | Load a JSONL file in batches |
| `events/management/commands/consume_events.py` | Run the consumer (its own container in compose) |
| `events/admin.py` | Read-only admin for events |
| `events/migrations/`, `accounts/migrations/` | Generated schema migrations |
| `events/tests/` | 40 tests: model cleaning, importer, ingest and read API, consumer callback, dashboard login, OpenAPI schema |
| `../docker-compose.yml` | Postgres, RabbitMQ, web, consumer. Ports bind to 127.0.0.1 |
| `../.env.example` | Template for the secrets file (never commit `.env`) |

## Design decisions worth knowing

- One dedupe key. `event_hash` (SHA-256 over the identifying fields, unique in the database) makes the file import, HTTP retries and RabbitMQ redelivery all safe to repeat.
- Honeypot input is hostile. NUL bytes are removed (PostgreSQL rejects them), lone surrogates replaced, long values truncated instead of rejected, and passwords keep their exact whitespace.
- The consumer acknowledges a message only after the database write. Malformed messages go to the `ingest.dead` queue, temporary failures are requeued.
- Secure by default. Every API view needs a login unless it says otherwise, and the API docs need a login too.
- Passwords captured from attackers are visible to anyone who can log in. Keep accounts few, and mask them before showing data in public.

## Next steps

1. Add a RabbitMQ publisher to the Go sensor (another `Sink` next to the file sink). Publish to exchange `events` with a routing key like `sensor1.ssh.login`.
2. Create a publish-only RabbitMQ user for the sensors, enable TLS on port 5671, and open it only to the sensor IPs.
3. Put a TLS reverse proxy (Caddy or nginx) in front of the web container, then set `DJANGO_HTTPS=1`.
4. Terraform and Ansible to create and configure the servers.
