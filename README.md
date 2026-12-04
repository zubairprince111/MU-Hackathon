# Cha-Bagan Ops AI

An AI incident commander for Kolapata Pay (AI Builders Hackathon 2026). The agent (the
"Sardar") detects, attributes and plans inside code guardrails. The human operator (the
"Malik") approves, rejects or takes over.

## Run it

Full stack (Docker Desktop): two API instances behind nginx, worker, PostgreSQL.

```
docker compose -f deploy/docker-compose.yml up --build
```

Then open http://localhost:8080/ui/ (nginx, port 8080).

Without Docker, using the in-memory store:

```
$env:CBO_ADAPTERS_STORE = "memory"; uv run uvicorn --factory api.main:app_factory --port 8765
```

Then open http://localhost:8765/ui/, pick a scenario and press **Run now**.

## Tests

```
uv run pytest
uv run ruff check .
uv run lint-imports
```

The fixtures are generated, not committed. See `docs/fixtures-inventory.md`.

## Where to read more

- `CLAUDE.md`: rules for this repository.
- `docs/ROADMAP.md`: build order.
- `docs/SPEC_CHECKLIST.md`: what judges check. `T` = proven by a test, `D` = verified in the demo.
- `docs/assumptions.md`: every reading we took where the spec is ambiguous.
