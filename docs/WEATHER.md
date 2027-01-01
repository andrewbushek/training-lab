# Weather

It comes from [Open-Meteo](https://open-meteo.com/en/docs), which is free for non-commercial use and needs no key.

## For a run you did

- The app looks up the hour and the place the session started, with the place rounded to about a kilometer. It never fills in a home town, a usual hour or today's weather instead.
- It is a model's estimate for that hour, not a measurement on your wrist, and not the weather of the whole route.
- Without a start time or place, or if the service doesn't answer, the app says the weather is unknown. Unknown never counts as mild.
- Each sync looks up three sessions, the newest first, until all have their weather.
- Starts from the last five days use recent forecasts, because the archive is a few days behind.

## For the days ahead

In Settings you choose a place, or let the app use where you last trained in the past week, or switch it off. Then choose mornings (5:00 to 12:00) or the whole day (5:00 to 22:00).

The plan shows up to two good hours a day. It prefers comfortable temperatures, little rain and wind, and daylight, and leaves out severe weather. Each suggestion covers one hour, so for a long run check the hours after it and local warnings too.

Coach gets the same hours and temperatures, never the place.
