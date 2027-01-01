# Photos and street maps

Runs and races open on a photo of the area, and routes are drawn on their real streets. On Today the two share one frame (`frontend/components/RunPicture.tsx`): the photo on one side, the route on its map on the other, and a line between them that can be dragged on the main card. If only one of them is known, it fills the frame. A day with nothing recorded yet shows the place where the athlete trains.

## How a photo is chosen

`backend/app/domain/scenery.py` matches by area, measured from the centers of public landmarks. It looks nothing up over the network.

- A run shows the neighborhood where it spent the most time, if that is at least a fifth of the run. Otherwise it shows the city it started in, or no photo.
- A race has no location, so only a city in its name counts. Otherwise the card shows the area of the latest run and says "Photo: where you train". A run that came without a location goes by its name too, because Garmin names runs after the municipality (`also` in `places.json`).
- An area's photos take turns, by day and then by start time, so neighbors in a list differ. A run or race keeps its own photo everywhere.

## Where a route comes from

Garmin's detail read leaves the route out, so a sync reads it from the original recording (`backend/app/garmin/fit.py` takes only the positions). Garmin hands back the file that was uploaded: mostly a zip with a FIT file from a watch, and sometimes a GPX or TCX file from another app. Each sync reads up to eight, newest first, until every session has been read once. This comes right after the day's own numbers, so a sync that is cut short has the newest sessions first. If a recording is no help, the sync asks Garmin's details for the route, with the number of points it wants. That second way hasn't been seen to work with a real account yet.

Garmin doesn't always answer, so the next syncs ask again for the ones that are missing, two of them each time and up to ten times per session. Until then the session's page says what Garmin answered, for example "No map yet. Garmin answered with error 404." A run typed in by hand has no file and stays without a route. Firestore can't hold a list inside a list, so `store/firestore.py` stores the points as one flat list, `track`.

## Add a place and its photo

One command does it, from `backend`, with the photo as JPEG or PNG:

```bash
.venv/bin/python scripts/add_photo.py ~/Downloads/park.jpg --area "Riverside Park" --at 40.802,-73.970 --km 2
```

`--at` is a public landmark in the middle of the area, never where you start, and `--km` is how far it reaches. Leave both out for an area you already have. Add `--city` for a whole city: then races with the city in their name, and sessions without GPS, get the photo too. Someone else's photo needs `--title`, `--author`, `--license`, `--license-url` and `--source`. `--help` lists the rest.

What it does, if you would rather do it by hand:

1. Crop it and save two WebP files in `backend/app/photos/`: `<id>.webp`, about 1200px wide and under 260 KB, and `<id>-small.webp`, 320px wide and under 30 KB. Save them without camera details, which can hold a place and a name.
2. Add an entry under its area in `backend/app/photos/photos.json`:
   - `id`: lowercase words joined by hyphens, the same as the file name.
   - `subject`: what the card calls the place.
   - `focus`: the part to keep in view when the frame crops it, such as `50% 40%`.
   - `"own": true` for the athlete's own photo. For anyone else's, `title`, `author`, `license`, `licenseUrl` and `source` instead, which the app shows as the credit.
3. For a new area, add it to `neighborhoods` or `cities` in `backend/app/photos/places.json`. Every area needs at least one photo.
4. Run the backend tests. `tests/test_places.py` checks names, sizes, credits, camera details and leftover files.

Someone else's photo needs a license that allows changes and sharing, such as CC BY, CC BY-SA, CC0 or public domain.

To take a place out, delete it from `places.json` and `photos.json`, with its two picture files. An app without any places works too: runs then show only their map.

## Street maps

Streets, parks and water come from [OpenFreeMap](https://openfreemap.org), which is free and needs no key or account. `frontend/lib/street-map.ts` loads the map squares around a route, and `frontend/components/StreetMap.tsx` draws them in the app's own colors.

- The service sees which squares are loaded, so roughly which neighborhood, and the internet address, as any website does. It never gets the route, its name, the account or the page it is shown on.
- A route loads at most 12 squares, and up to 80 stay in memory. The app saves none, but the browser's own cache may keep them, as with any website.
- If the service is down, the route is drawn without streets.
- Every screen with a map needs `MapCredit`. The map data's license requires it. Photos need `PhotoCredits` on the same screen.

## What stays private

Hosting serves the frontend to anyone, so place names, photos and credits exist only in the backend, behind sign-in, and photos stay in page memory until the page closes. A test fails if a place name or photo appears in the frontend. Start points and the photo areas on Today are left out of anything saved on the device.
