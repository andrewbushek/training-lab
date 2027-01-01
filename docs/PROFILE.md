# Your profile

A new installation knows nothing about you: no name, age, race, goal or place. You fill in what you like in Settings, and everything else stays empty rather than guessed.

## Where it is kept

Online, the profile belongs to the signed-in Google account, in Firestore under a hash of its id. On your own computer, it is a file in `backend/data/profiles` that only your user can read. It never goes into the code, the website's files, logs or error messages.

Only the profile is kept per account. Sessions, notes, plans and keys belong to the installation as a whole. **So don't let a second person in**: the one allowed address is what keeps the rest private.

## Import one

Settings can also read a JSON file, and shows it to you before anything is saved:

```json
{"schemaVersion": 1, "athlete": {"name": "Sam", "goalMarathonSeconds": 14400}}
```

- At most 32 KB, and only known fields. A file with anything else is refused.
- It only works for an empty profile. Change an existing one in Settings.
- Keep the file out of this folder's git history.

`backend/scripts/import_profile.py` does the same online from a terminal. It only shows what it would do until you add `--write`.

## Race courses

A race can hold its course: a distance, and up to 400 heights. The browser takes them from a GPX file you choose. The file and every position in it stay on your device.
