# Taleem Studio backend

FastAPI service, background worker and processing pipeline for the Taleem Ka Safar
Content Intelligence Studio. See the repository root `README.md` and `LOCAL_SETUP.md`.

```bash
uv sync                      # install dependencies
uv run alembic upgrade head  # create / migrate the database
uv run python -m app.api     # API on 127.0.0.1:8000
uv run python -m app.worker  # background worker
uv run pytest                # tests
```
