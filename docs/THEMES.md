# Appearance

**More → Appearance**, also in Settings, offers Device, Light and Dark and changes the app immediately. Device follows the operating system. Each browser stores an explicit choice in `training-lab-theme-v1`; this contains only `light` or `dark` and is independent of sign-in and training-data caches.

The initial document script applies the choice before the body paints. The mounted provider follows system changes when set to Device and synchronizes changes from other tabs. Unavailable storage never blocks startup or changes authentication: the choice works for the current visit, and the controls report that it could not be saved.

`app/clean.css`, loaded last, sets the palette for both themes, and `app/scenery.css` the colors of maps, race bibs and words over photos. `app/theme.css` holds older shared media/chart tokens. Charts use CSS variables so mounted series, tick labels, legends and tooltips change without refetching training data. A race bib stays light in both themes. Calendar numerals use contrasting foregrounds in both themes.

## Verification

- `npm test` includes resolution, first-paint script, blocked storage, provider/system changes, cross-tab updates, cleanup, and color-contrast tests.
- `npx tsc --noEmit` and `npm run build` validate the source and static export.
- Browser release checks: 390 px and desktop views; switch with click and keyboard; light/dark Today, Log calendar, Recovery, Coach, Plan, Health, Settings and More; persistence across reload/navigation; Device mode across system appearance changes; cross-tab reset; blocked storage; readable chart hover details; no horizontal overflow or hydration errors.
- In both themes, text colors meet WCAG AA's 4.5:1 ratio against page, recessed and card surfaces, and effort and caution colors against page and card surfaces. Control borders meet 3:1 against the control surface. These automated palette checks supplement, rather than replace, rendered-browser checks.
