# Contributing

Ideas, fixes and translations are welcome. For anything big, open an issue first, so nobody works for nothing.

## Run the tests

```bash
cd backend && PYTHONPATH=. .venv/bin/python -m pytest -q
```

```bash
cd frontend && npm test && npx tsc --noEmit
```

```bash
cd coach && npm install --ignore-scripts && npm test
```

The same tests run on every pull request.

## Please keep to these

- **Invented data only.** No real runs, places, names, health numbers or screenshots of them, in code, tests or issues. `fixtures/generate_sample.py` makes the sample.
- **No keys.** They belong in `.env`, which git ignores. If one ever lands in a commit, revoke it: deleting the file is not enough.
- **Nothing leaves the app unasked.** A change that sends anything to another service says so in its guide and in the pull request.
- Coach keeps an Anthropic API key. Anthropic doesn't allow apps to sign people in with their Claude plan.

After changing the sample, make the website's copy of it again:

```bash
cd backend
PYTHONPATH=. .venv/bin/python ../fixtures/generate_sample.py
DATA_MODE=demo AUTH_REQUIRED=false PYTHONPATH=. .venv/bin/python -m app.export_catalog
```

After adding or changing an API route, make the gateway's list again with `python3 deploy/generate_gateway.py`.
