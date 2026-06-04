# URL Shortener

Note: Quickly vibecoded url shortner. Will be improved over time.
Simple FastAPI URL shortener with CRUD endpoints protected by a static bearer token loaded from `.env`.

Data is persisted in SQLite at `./data/shortner.db` by default.

## Run

```bash
python -m uvicorn app.main:app --reload
```

Or with Docker:

```bash
docker compose up --build
```

## API

All `/api` routes require:

```http
Authorization: Bearer change-me
```

Create a short link:

```bash
curl -X POST http://127.0.0.1:43249/api/links \
  -H "Authorization: Bearer change-me" \
  -H "Content-Type: application/json" \
  -d '{"target_url":"https://example.com","custom_code":"example"}'
```

List links:

```bash
curl -H "Authorization: Bearer change-me" http://127.0.0.1:43249/api/links
```

Open a short URL:

```bash
curl -I http://127.0.0.1:43249/example
```
