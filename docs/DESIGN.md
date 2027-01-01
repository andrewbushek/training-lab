# Training Lab design system

Training Lab is one runner's home base: what to do today, how the week is going,
how the body is holding up, and a coach to talk to. It is used mostly on a phone,
often outdoors or first thing in the morning. Every screen should answer its main
question in the first screenful, with nothing to tap first.

The reference implementation is the Today screen, `frontend/app/page.tsx`. Match
it. The look comes from `frontend/app/clean.css`, loaded last, and `scenery.css`
just before it (photos, race bibs and street maps). The older stylesheets still do
most of the layout. Change the look in these two.

Rules in `clean.css` start with `#app`, the frame in `Shell.tsx`, so they win over
the older layers. Anything drawn outside that frame misses them: attach pop-ups to
`#app`, as the Coach sheet does. The sign-in and error screens have their own rules
at the end of the file.

## Principles

1. **Answer first.** The top of each screen is the answer (today's session, this
   week's miles, last night's sleep), set large. Explanation comes after, smaller.
2. **No chrome before content.** No banners, eyebrow labels, kickers or tab strips
   above the answer. Do not hide a screen's main content behind tabs. If a screen
   has secondary material, put it lower on the page or in a `<details>`.
3. **White cards on a soft grey page.** A card holds one thing or one list, and the
   page showing between cards is what separates them. No outlines and no visible
   shadows. Never nest cards: a quieter area inside one uses `--surface-2`.
4. **Numbers are the display type.** Key figures use the condensed face of a race
   number (`--bib`), large, with the unit small and muted beside them. Use tabular
   figures. Rows and sentences stay in the text face.
5. **Color carries effort.** The effort palette means the same thing everywhere.
   Do not use those colors for decoration. Black does the acting: buttons, links
   and whatever is chosen.
6. **Plain words.** The athlete is not an engineer. Say "Fitness", "Fatigue" and
   "Form", with the Garmin term (CTL, ATL, TSB) only as a secondary hint. Sentence
   case everywhere. No all-caps labels, no monospace labels, no "A · B · C" meta
   strings longer than two items.
7. **Quiet honesty.** Privacy, method and data-source notes stay available but
   live in a `<details>` at the bottom of the section, not above the content.
8. **A touch of its own.** A countdown is a race bib with pin holes, a run is drawn
   on its real streets, and a run or race opens on a photo of the place. Keep these
   to runs and races. Everything else stays plain.

## Tokens (defined in `clean.css`, both themes)

| Token | Use |
| --- | --- |
| `--bg`, `--bg-2` | Page, and recessed areas (tracks, inactive chips) |
| `--surface`, `--surface-2` | Cards and tiles, and quieter areas inside them |
| `--ink`, `--muted`, `--faint` | Text, secondary text, least important text |
| `--line`, `--line-strong`, `--control-line` | Hairlines between rows, hover borders, input borders |
| `--brand`, `--on-brand`, `--brand-wash` | The one action color, black or white: primary buttons, links, today |
| `--segment` | The chosen part of a segmented control |
| `--float-shadow` | The phone's tab bar, and nothing else |
| `--easy`, `--long`, `--hard`, `--strength`, `--rest` | Effort palette |
| `--amber`, `--danger` | Caution and errors only |
| `--radius-card` (26px), `--radius-tile` (22px) | Card and tile corners. Controls are pills |
| `--logo-line` | The road in the logo |
| `--map-*`, `--bib-*`, `--on-photo`, `--photo-shade` (in `scenery.css`) | Maps, race bibs, words over photos |

Set effort color with a `data-effort="easy|long|hard|strength|rest|cross"`
attribute; it sets `--effort` for everything inside. Classify a session with
`sessionEffort()` from `frontend/lib/effort.ts`.

Never hard-code a hex color in a component or page stylesheet. Use tokens so both
themes work. Check every screen in light and dark.

## Type

- Text and headings: the phone's own font on iPhone, DM Sans elsewhere
  (`var(--sans)`), weights 400 to 600.
- Large figures: Barlow Condensed 700 (`var(--bib)`). Add a new one to the list of
  large figures in `clean.css`.
- `h1` once per screen, 28px, the screen's subject. `h2` 19px for sections.
- Body 16px, secondary 14 to 15px, smallest 13px. Nothing below 13px.

## Components already built (reuse, do not re-create)

- `.btn` (filled), `.btn-ghost` (grey) and `.btn-white` (on the page), all pills, and
  `.round-btn` for a single icon. One filled button per view.
- `PhotoCard`, `PhotoThumb` and `PhotoCredit` (`components/PhotoCard.tsx`): a photo of
  the place with a chip, a title and one figure. Without a photo it is a white card.
  `PhotoCredits` lists every photo on a screen, folded at its end.
- `NextRace` and `RaceCourse` (`components/RaceCards.tsx`), and `.race-bib` for a
  countdown.
- `RaceProfile` (`components/RaceProfile.tsx`): a race's rise and fall, readable at any
  mile by finger, pointer or arrow keys. Climbs are red and numbered to match the list
  under the chart, so nothing depends on color alone. `CourseLine` is the same line
  drawn small.
- `StreetMap` (`components/StreetMap.tsx`): the streets behind a route. Show
  `MapCredit` on the same screen. See `PHOTOS.md` for photos and maps.
- `.hero` with `.hero-label`, `.hero-figure`, `.hero-pace`, `.hero-purpose`, `.hero-actions`.
- `WeekLanes` (`components/WeekLanes.tsx`): the week as seven effort-colored bars.
- `.vitals` / `.vital`: metric tiles with label, figure and a one-line read.
- `RunPicture` (`components/RunPicture.tsx`): a run's place and its route in one frame, parted
  by a line that leans like the road in the logo. `slide` makes the line draggable: only on
  the main card, one per screen. The route is always the logo's road color here, because the
  card's words say how hard it was. `PlacePicture` is the photo alone, for a day not run yet.
- `RouteThumb` (`components/RouteShape.tsx`): a recorded route in a small square.
- `.run-card`: a finished session with its picture, name and three stats.
- `Shell` with `title` and `note`: on a phone the header itself names the page, with the last
  sync under it, so the first card starts higher. Today uses it. Keep a real heading in the
  page for screen readers.
- `.section-head`: a section heading with one optional link on the right.
- `.seg`: segmented control, for switching a view's range or filter only.
- `.tabbar`: the phone's five tabs, one white pill resting on the page in line with
  the cards. Every tab keeps its name. The page fades out before it, and it is the
  only thing with a shadow you can see.
- `.dotted`: short facts joined by a dot, each kept whole when the line wraps.
- `.flag`: a caution note.

## Logo

`Logo` (`components/Logo.tsx`) is a lab flask that is also a road. The saved-app icons
(`app/icon.svg`, `public/favicon.ico` and `public/icons/`) use the same drawing. When
it changes, redraw them and raise `?v=` in `app/layout.tsx` and
`public/manifest.webmanifest`: saved copies look for a new icon only when its address
changes.

## Layout

- Phone first, 375px wide. Side gutter 16px. No horizontal page scroll.
- Touch targets at least 44px. Primary actions 48px tall.
- Any grid or flex parent of text needs `min-width: 0` on its children.
- Do not put `display: grid` or `display: flex` on an element that holds bare
  text mixed with inline tags (`li`, `p`, `td`, `summary`, `label`).
- Desktop: content column up to 1180px; let tiles go to four across. Screens with a
  single column sit in the middle.

## Motion

Only motion that answers an action (opening, sending, saving). No entrance
animations. Respect `prefers-reduced-motion`.

## Copy

- Buttons say what happens: "Save meal", "Use this plan", "See the run".
- Errors say what happened and what to do next. They do not apologise.
- Empty states invite the next action.
