# Coach

A small service that asks Claude, through the official [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) and your own Anthropic API key. The app works without it.

## On your own computer

1. Make a key on [Anthropic's page for API keys](https://platform.claude.com/keys/api-keys), and copy it right away. The account there is separate from a Claude plan, and needs some credit: buy a little under Billing, or link the credits of your plan (see [What it costs](#what-it-costs)).
2. Install Coach and copy its settings file, then put your key behind `ANTHROPIC_API_KEY=` in `coach/.env`:

   ```bash
   cd coach
   npm install
   cp .env.example .env
   ```

3. Start it in a terminal of its own:

   ```bash
   node --env-file=.env src/server.mjs
   ```

Then take the `#` off the two Coach lines in `backend/.env`, and start the app's engine again. To try Coach with the sample, start the engine like this instead:

```bash
COACH_ENABLED=true COACH_SERVICE_URL=http://127.0.0.1:8081 .venv/bin/uvicorn app.main:app --port 8080
```

Started like this, Coach only answers on this computer.

## What Claude gets to see

- What you write to Coach, and the last messages of that conversation.
- Numbers, dates and short fixed labels: two weeks of training, sleep, recovery and load, the plan, the goal, and the forecast with its time zone. A season plan also gets weekly totals, and a race its distance, date and climbs.
- For a meal estimate, only the photos and the description you picked.

It never gets your name, notes, places, routes, race names or keys. `build_context` in `backend/app/services/coach.py` makes the list, and `backend/tests/test_coach.py` checks it.

Claude gets no tools here: it can't browse, open files or change anything. A suggested week is checked by the planner, and saved only when you accept it.

## What it costs

Anthropic bills your API account. Each answer is stopped at a ceiling: about 10 cents for a chat, a brief or a meal, 30 for a weekly review or a batch of runs, and 40 for a season plan. One answer is written at a time.

Claude's Max, Ultra and Team plans include [monthly API credits](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans). Link them to the Console organization your key comes from, and they are used first. Free and Pro don't include them.

Why a key, and not the plan itself? [Anthropic's rules](https://code.claude.com/docs/en/legal-and-compliance) ask apps like this one to use an API key, and don't allow them to sign people in with a Claude plan.

## Online

Run it as a private Cloud Run service that only the API's service account may call, with a service account of its own that can read one secret: the key. Never give `allUsers` or `allAuthenticatedUsers` access. It has no sign-in of its own, because Cloud Run checks the caller first.

| Setting | Meaning |
| --- | --- |
| `COACH_ENABLED` | Exactly `true` to switch it on. |
| `COACH_SECRET_PROJECT` | The Google Cloud project that holds the key. |
| `COACH_SECRET` | The name of the secret in Secret Manager, such as `ANTHROPIC_API_KEY`. |
| `COACH_SECRET_VERSION` | A version number, or `latest` (the default). |
| `PORT` | 8080 unless set. |

On Cloud Run the key only comes from Secret Manager, even if `ANTHROPIC_API_KEY` is set.

## Routes

`GET /health` answers `{"ok":true}`. `POST /coach`, `/season`, `/runs`, `/brief` and `/review` take `{"question": "...", "context": {...}}` and answer `{"answer": "...", "model": "sonnet"}`. `POST /meal-analysis` takes photos and a caption. Errors are short fixed messages, and questions, answers and keys are never logged. The prompts and limits are in `src/coach.mjs`.
