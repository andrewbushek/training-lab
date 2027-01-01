# Put it online

To use the app on your phone, it has to run in your own Google Cloud project, behind your own sign-in. There is no installer for this yet. This page lists the parts, the settings and the rules, for someone who knows their way around Google Cloud, or has an assistant who does. Google asks for a billing account.

**Use a private copy of this project.** Your places and photos belong in it, and the release logs name your project and addresses.

## The parts

| Part | What it does |
| --- | --- |
| Firebase Hosting | Serves the website's files. They hold nothing private. |
| Firebase Authentication | Google sign-in. Switch off every other way to sign in. |
| API Gateway | The only way in from the internet. Checks the sign-in. |
| Cloud Run, the API | Private. Only the gateway's service account may call it. |
| Cloud Run, Coach | Optional and private. Only the API's service account may call it. |
| Firestore | Your data, closed to browsers by `firestore.rules`. |
| Secret Manager | The Garmin key, and Coach's Anthropic key. |

## Rules that keep it private

- Keep `AUTH_REQUIRED=true` and exactly one address in `ALLOWED_EMAIL`. Without an address, the app refuses everyone.
- Deploy both services with `--no-allow-unauthenticated`. That doesn't undo an earlier public grant, so look at who may call them afterwards. Never give `allUsers` or `allAuthenticatedUsers` access.
- Give the gateway, the API and Coach a service account each, with only what it needs: the gateway may call the API, the API may call Coach, use Firestore and read the Garmin key, and Coach may read its own key. Never Owner or Editor. Don't download service account keys.
- Never put a key in code, a command, a chat, a log or a file you keep.
- Run one instance of the API. A sync is only kept from running twice within one.

## Settings of the API

```bash
DATA_MODE=live
SECRET_SOURCE=gcp
STORE=firestore
GOOGLE_CLOUD_PROJECT=your-project
AUTH_REQUIRED=true
AUTH_PROXY=gcp-api-gateway
ALLOWED_EMAIL=the one Google account that may sign in
CORS_ORIGINS=https://your-project.web.app,https://your-project.firebaseapp.com
COACH_ENABLED=false
```

Optional: `COACH_SERVICE_URL` with `COACH_ENABLED=true` ([Coach](../coach/README.md)), `MEDIA_BUCKET` ([photos and recordings](MEDIA.md)), `TRANSCRIBE_ENABLED` ([voice](VOICE.md)), `GARMIN_SECRET_ID` if the secret isn't called `GARMIN_PERSONAL_API_KEY`, and the two groups at the end of this page.

## First time

1. Create the project, Firestore, a Firebase web app with Google sign-in, and the service accounts above.
2. Create the secrets, and put the keys in with Secret Manager's own page, or on Windows with the helper, which hides what you paste:

   ```powershell
   $ProjectId = Read-Host 'Project ID'
   $PersonalAccount = Read-Host 'Google account that owns it'
   $AllowedEmail = Read-Host 'Google account that may sign in'
   $RunEnv = "^|^DATA_MODE=live|SECRET_SOURCE=gcp|STORE=firestore|GOOGLE_CLOUD_PROJECT=$ProjectId|AUTH_REQUIRED=true|AUTH_PROXY=gcp-api-gateway|ALLOWED_EMAIL=$AllowedEmail|COACH_ENABLED=false|CORS_ORIGINS=https://$ProjectId.web.app,https://$ProjectId.firebaseapp.com"
   ```

   ```powershell
   pwsh -File deploy/import-secret.ps1 -ProjectId $ProjectId -PersonalAccount $PersonalAccount -SecretId GARMIN_PERSONAL_API_KEY
   ```

3. Deploy the API from this folder with the settings above (`$RunEnv` is the form `gcloud run deploy --set-env-vars` takes), and Coach from `coach`.
4. Make the gateway's configuration, and create the gateway with it. The file holds your addresses, so git ignores it:

   ```bash
   python3 deploy/generate_gateway.py --project PROJECT_ID --run-url API_ADDRESS --output deploy/gateway.generated.json
   ```

5. Build the website with your Firebase web app's public settings and the gateway's address, and deploy it with the Firestore rules and indexes:

   ```bash
   cd frontend
   npm ci
   NEXT_PUBLIC_FIREBASE_API_KEY=... NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=PROJECT_ID.firebaseapp.com NEXT_PUBLIC_FIREBASE_PROJECT_ID=PROJECT_ID NEXT_PUBLIC_API_BASE=https://GATEWAY_HOST npm run build
   ```

Deploy the API and the gateway before the website, also later on: a new screen may need a new route.

## Check before you trust it

- Without signing in, and with another Google account, every request is refused.
- The API's and Coach's own Cloud Run addresses refuse a browser.
- After signing out, the browser shows nothing of yours.
- A sync finishes, and the data is still there after the API restarts.

## The Release button

Once it runs, new versions can go live from GitHub, in a browser or the phone app: **Actions, Release, Run workflow**, then choose what to do. [The workflow](../.github/workflows/release.yml) only starts by hand.

| Choice | What it does |
| --- | --- |
| Put the latest version live | Runs every test, builds everything, and gets it ready without touching the live app. Then switches Coach, the API, the gateway and the website, and checks that they answer. If anything fails, the old version comes back. |
| Go back to the version before | Switches all four to what was live before the last release. It goes back one version, once. |
| Only check, change nothing | Confirms that the button can still do every step. This is what an untouched form does. |

It changes code only. Settings, secrets, database rules and scheduled jobs stay as they are, and if a version needs one of those, change it first. It can't sign in as you, so open the app afterwards and look.

Connect it once, on a computer where `gcloud` is signed in as the project's owner and `gh` as the repository's. Both Cloud Run services, the gateway and the website have to be there already, with service names that end in `-api` and `-coach` (or name them with `--api` and `--coach`):

```bash
python3 deploy/setup_release.py --project PROJECT_ID --account OWNER_EMAIL
```

It reads what is live, prints every change it wants to make, and waits for a typed yes. There is no key to store: Google trusts one workflow file, on `main` of this one repository, started by hand. Run it again after renaming the repository, the workflow file or a service.

The code this button puts live can read your data, so guard the GitHub account that can change `main`, with two-factor sign-in on. To switch the button off:

```bash
gcloud iam workload-identity-pools delete training-lab-release --location global --project PROJECT_ID --account OWNER_EMAIL
```

## Scheduled notes

Three Cloud Scheduler jobs can call the private API directly, as the one service account named in `SCHEDULER_INVOKER`. The gateway doesn't know these routes.

| Route | What it does |
| --- | --- |
| `POST /internal/sync` | A nightly sync. |
| `POST /internal/brief` | Syncs, then has Coach write the morning brief, once last night's sleep is in. |
| `POST /internal/review` | Syncs, then has Coach write the Sunday review and any suggestion for the plan. Once per week. |

The brief and the review need Coach, and you must have opened the app once before, so the jobs know whose profile to read.

## Notifications

Without these three settings the app hides the switch, and the scheduled notes are still written:

- `VAPID_PUBLIC_KEY`: the public half of a web push key (base64url, uncompressed P-256 point).
- `VAPID_PRIVATE_KEY`: the private half (base64url, 32 bytes), from Secret Manager. A new pair signs every phone out of notifications.
- `VAPID_SUBJECT`: the app's own `https://` address. Not a person's email.
