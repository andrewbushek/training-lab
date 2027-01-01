# Training Lab

Your Garmin training on one calm page: what to do today, every run as a photo of the place and its route on a street map, a week that bends around your recovery, and a coach you can talk to.

It runs on your own computer, or in your own cloud account with your own sign-in. There is no service behind it and nothing to sign up for.

<p>
  <img src="docs/images/today.webp" width="32%" alt="Today: a photo of the Golden Gate Bridge beside the run's route on a street map, 6.2 miles at 8:25 per mile, and the week so far">
  <img src="docs/images/run.webp" width="32%" alt="A long run: a photo of Golden Gate Park and the route on a map, darker where it was faster">
  <img src="docs/images/plan.webp" width="32%" alt="Plan: miles this week, a bar for each day, and the week day by day">
</p>

*The sample that comes with it: an invented athlete running and riding in San Francisco.*

## What it does

- **Today** shows the session of the day, or the run you just did. Drag the line between the photo and the map.
- **Plan** lays out runs, rides, lifting and rest, and eases off when sleep, HRV and Body Battery say so.
- **Training** lists every run, ride, surf or other session with its route. Runs are colored by pace.
- **Races** counts down, and reads the climbs from a course file you add.
- **Load, Fitness, Recovery, Energy and Meals** keep the rest of the numbers, each with a sentence on what it means.
- **Coach** is optional. It is Claude, with your own API key. It reads your numbers, answers questions and suggests changes to the week, which you accept or not.

It is made for a phone first, in light and dark.

## Try it with the sample

You need [Python](https://www.python.org/downloads/) 3.12 or 3.13, and [Node](https://nodejs.org) 22 or 24. The commands are for a Mac or Linux.

Download this project, open a terminal in its folder, and start the app's engine:

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8080
```

Open a second terminal in the same folder, and start the website:

```bash
cd frontend
npm install
cp .env.local.example .env.local
npm run dev
```

Then open <http://127.0.0.1:3000>.

## Use your own Garmin data

1. In Garmin Connect on the web, open Settings, then Personal API Key, and create a key. It is free, and you see it only once. [Garmin's page](https://developer.garmin.com/gc-developer-program/personal/personal-api/) has the details.
2. Copy the settings file, and put the key behind `GARMIN_PERSONAL_API_KEY=` in it:

   ```bash
   cd backend
   cp .env.example .env
   ```

3. Stop the engine with Ctrl+C and start it with your settings:

   ```bash
   .venv/bin/uvicorn app.main:app --port 8080 --env-file .env
   ```

4. Reload the page. It reads your last four months by itself, in a minute or two. Older routes and the weather of each run arrive a few at a time, with every refresh.

The app only reads from Garmin, and never changes anything there. Your data is kept in `backend/data` on your computer. Delete that folder to start over. When the key expires, make a new one and put it in `.env`.

Garmin gives this key to individuals, for their own data and not for commercial use.

## Add Coach

Coach needs your own API key from [platform.claude.com](https://platform.claude.com). You pay Anthropic for what it uses: an answer is stopped at about 10 cents, and a whole season plan at about 40. Claude's Max, Ultra and Team plans include [monthly API credits](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans) that can cover it.

[coach/README.md](coach/README.md) takes you through it, and says exactly what Coach gets to see.

## Make it yours

- **Your places and photos:** the sample knows San Francisco. Runs anywhere else show their map, and a photo too once you add your own areas. [docs/PHOTOS.md](docs/PHOTOS.md) explains how.
- **Your goals, races and location:** in the app, under Settings.
- **How it looks:** [docs/DESIGN.md](docs/DESIGN.md).

## On your phone

That needs the app online, behind your own Google sign-in. It takes some knowledge of Google Cloud: [docs/DEPLOY.md](docs/DEPLOY.md) lists the parts, the settings and the rules that keep it private. Work in a private copy of this project, because your own places and photos belong in it.

## What stays private

- On your own computer, the app only answers on that computer.
- The street maps come from [OpenFreeMap](https://openfreemap.org), which sees roughly which neighborhood is on screen, never the route. The weather comes from [Open-Meteo](https://open-meteo.com), which gets a run's rounded start point and time, and the place you choose for the forecast.
- Coach gets numbers, dates, what you write to it and the meal photos you choose. The app never adds your name, your places or your routes.

Anything else that sends data out, such as voice messages, is off until you set it up, and its guide says what goes where.

## How it is built

| | |
| --- | --- |
| `backend` | FastAPI: reads Garmin, keeps the data, works out load, recovery and the plan |
| `frontend` | Next.js website, exported as plain files |
| `coach` | A small Node service that asks Claude |
| `deploy` | The gateway's routes, and a button to release from GitHub |
| `docs` | [Architecture](docs/ARCHITECTURE.md), [planning rules](docs/PLANNING.md), [weather](docs/WEATHER.md), [profile](docs/PROFILE.md), [speed and caching](docs/PERFORMANCE.md), [voice](docs/VOICE.md), [meals](docs/MEALS.md), [media](docs/MEDIA.md), [light and dark](docs/THEMES.md) |

[CONTRIBUTING.md](CONTRIBUTING.md) says how to run the tests and suggest a change.

The plan and the coach follow general training rules. They are not medical advice.

## License

[MIT](LICENSE). Photos, maps and fonts belong to other people: [CREDITS.md](CREDITS.md).

Garmin, Garmin Connect and Body Battery are trademarks of Garmin Ltd. or its subsidiaries. Claude is a trademark of Anthropic. This project is independent, and neither company made or endorses it.
