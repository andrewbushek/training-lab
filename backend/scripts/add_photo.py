"""Add a photo of a place where you train, from the backend folder:

    .venv/bin/python scripts/add_photo.py PHOTO --area "Riverside Park" --at 40.802,-73.970 --km 2

It saves the two sizes the app needs, without the camera's hidden details, and adds the area if
it is new: --at is a landmark in its middle, and --km how far it reaches. Use --city for a whole
city, whose name then also fits races and sessions without GPS. Your own photo needs nothing
else. Someone else's needs --title, --author, --license, --license-url and --source.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.domain.scenery import FOLDER, plain  # noqa: E402

CREDIT = ("title", "author", "license", "licenseUrl", "source")
SIZES = (("", 1200, 250_000), ("-small", 320, 28_000))


def slug(text: str) -> str:
    return plain(text).replace(" ", "-")


def webp(picture: Image.Image, width: int, most: int) -> bytes:
    """As sharp as fits. A busy photo gets a little smaller rather than blurry."""
    for wide in (width, width * 5 // 6, width * 2 // 3):
        wide = min(wide, picture.width)
        small = picture.resize((wide, round(picture.height * wide / picture.width)), Image.LANCZOS)
        for quality in range(84, 40, -6):
            out = io.BytesIO()
            small.save(out, "WEBP", quality=quality, method=4)
            if out.tell() <= most:
                return out.getvalue()
    raise SystemExit("This photo stays too big. Crop it first.")


def add(args: argparse.Namespace, folder: Path = FOLDER) -> str:
    places = json.loads((folder / "places.json").read_text(encoding="utf-8"))
    photos = json.loads((folder / "photos.json").read_text(encoding="utf-8"))
    credit = {key: (getattr(args, re.sub("[A-Z]", lambda letter: "_" + letter[0].lower(), key)) or "").strip() for key in CREDIT}
    if any(credit.values()) and not all(credit.values()):
        raise SystemExit("Someone else's photo needs all of --title, --author, --license, --license-url and --source.")
    area = next((row for rows in places.values() for row in rows if slug(args.area) in (row["id"], slug(row["name"]))), None)
    if not area:
        try:
            lat, lon = (float(part) for part in (args.at or "").split(","))
        except ValueError:
            raise SystemExit(f"“{args.area}” is a new area, so say where it is: --at LATITUDE,LONGITUDE") from None
        if not slug(args.area) or abs(lat) >= 85 or abs(lon) > 180 or not 0 < args.km <= 60:
            raise SystemExit("That isn't a place on the map.")
        area = {"id": slug(args.area), "name": args.area.strip(), "lat": lat, "lon": lon, "radiusKm": args.km}
        places["cities" if args.city else "neighborhoods"].append(area)
    try:
        with Image.open(args.photo) as opened:
            picture = ImageOps.exif_transpose(opened).convert("RGB")
    except OSError:
        raise SystemExit("This isn't a photo the app can read. Save it as JPEG or PNG first.") from None
    subject = (args.subject or area["name"]).strip()
    taken = {row["id"] for rows in photos.values() for row in rows}
    name = next(name for name in (slug(subject) or area["id"], *(f"{slug(subject) or area['id']}-{n}" for n in range(2, 99))) if name not in taken)
    files = {f"{name}{ending}.webp": webp(picture, width, most) for ending, width, most in SIZES}
    photos.setdefault(area["id"], []).append({"id": name, "subject": subject, **(credit if all(credit.values()) else {"own": True}), "focus": args.focus})
    for file, data in files.items():
        (folder / file).write_bytes(data)
    (folder / "photos.json").write_text(json.dumps(photos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lists = ",\n".join(f'  "{kind}": [\n' + ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in rows) + "\n  ]" for kind, rows in places.items())
    (folder / "places.json").write_text("{\n" + lists + "\n}\n", encoding="utf-8")
    return f"Added {name} to {area['name']}. Restart the app to see it."


def arguments(given: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("photo", type=Path)
    parser.add_argument("--area", required=True, help="an area you have, or the name of a new one")
    parser.add_argument("--at", metavar="LAT,LON", help="a public landmark in its middle, never where you start")
    parser.add_argument("--km", type=float, default=2, help="how far it reaches from there (2 unless you say)")
    parser.add_argument("--city", action="store_true", help="a whole city, not a part of one")
    parser.add_argument("--subject", help="what the photo shows, if not the area itself")
    parser.add_argument("--focus", default="50% 50%", help="the part to keep in view, such as '50%% 40%%'")
    for name in ("title", "author", "license", "license-url", "source"):
        parser.add_argument(f"--{name}")
    return parser.parse_args(given)


if __name__ == "__main__":
    print(add(arguments()))
