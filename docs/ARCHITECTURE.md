# Architecture

Training Lab is a private dashboard for one athlete per installation. Every personal detail is data, kept apart from the code.

## The parts

- **Website** (`frontend`): Next.js, exported as plain files. On a phone, Today, Plan, Coach, Training and Meals are tabs, and the other screens are under the three dots.
- **API** (`backend`): FastAPI. It alone talks to Garmin, keeps the data, and works out load, recovery and the plan. No answer ever holds a key or a token.
- **Coach** (`coach`): optional. A small service that asks Claude. Only the API can reach it.
- **Storage**: one file on your own computer, or Firestore online. The website's own copies are for speed only, and go when you sign out.

## Two ways to run it

| | On your own computer | Online |
| --- | --- | --- |
| Sign-in | None, so the API only answers on that computer | Google sign-in, for one allowed email address |
| Data | `backend/data`, readable by your user only | Firestore, closed to browsers |
| Garmin key | `backend/.env` | Secret Manager |
| Coach | Beside the API | A private service only the API may call |

A deployed API ignores the settings that switch sign-in off, and refuses a key from its environment.

## Online, who trusts whom

The browser signs in with Firebase and calls API Gateway with its token. The gateway checks the token and calls the private API with a service account of its own. The API checks the original token again: its signature, that it wasn't revoked, a verified Google account, and the one allowed address. If that address isn't set, everyone is refused. Firestore's rules refuse every browser. In a browser, only pages on the addresses you list may call the API.

## From Garmin to the screen

1. The API exchanges your Garmin key for a token, and keeps it with the data until it runs out.
2. A sync runs when you ask, when you open the app and the last one is over three hours old, or from a scheduled job. Reading a page never starts one, and nothing is ever written back to Garmin.
3. Sessions, sleep and daily numbers come first. Details, routes and weather follow within a limit of 80 questions and 8 minutes per sync. What doesn't fit continues next time, and a pause that Garmin asks for is always kept.
4. Routes come from each session's original recording, a few per sync, the newest first. Only the positions in it are read.
5. Weather belongs to the hour and place a session started. If either is missing, the app says so instead of guessing. See [WEATHER.md](WEATHER.md).
6. Load, recovery, flags and the plan are worked out from what is there. A goal you didn't set stays empty. See [PLANNING.md](PLANNING.md).

## Coach

Off by default. Asking sends your question and a short summary in numbers, and the answer comes back as plain text. A suggested week goes through the same rules as your own changes, and counts only when you accept it. Two scheduled notes, a morning brief and a Sunday review, run only if you set them up. See [coach/README.md](../coach/README.md).

## The sample

`fixtures/sample.json` is an invented athlete. `fixtures/generate_sample.py` makes it, along real streets from `fixtures/routes.json`. When you run the API without settings, it serves this sample, moved in time so that it ends today. `frontend/data` holds the same sample for the website to open without the API.
