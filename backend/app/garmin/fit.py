"""Where a recording went, read from the original file.

Garmin keeps the file that was uploaded, mostly packed in a zip. From a watch it is
in FIT, Garmin's own format: definitions that say how a message is laid out, each
followed by messages in that layout. A session brought in from another app can be a
GPX or TCX file, which are text. Only positions are read here. Heart rate, pace and
splits come from the detail read.
"""

from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
from typing import NamedTuple

RECORD, LATITUDE, LONGITUDE = 20, 0, 1
DEGREES = 180 / 2**31
NO_POSITION = 0x7FFFFFFF
MOST_BYTES = 40_000_000
MOST_FILES = 12
DAMAGED = (struct.error, IndexError, KeyError)
WRITTEN = re.compile(rb"<(?:\w{1,20}:)?(?:gpx|TrainingCenterDatabase)\b", re.IGNORECASE)
NUMBER = rb"(-?\d{1,3}(?:\.\d{1,20})?)"
GPX_POINT = re.compile(rb"<(?:\w{1,20}:)?trkpt\s[^<>]{0,300}>")
GPX_PLACE = {name: re.compile(rb"\b" + name + rb"\s*=\s*[\"']\s*" + NUMBER) for name in (b"lat", b"lon")}
TCX_PLACE = re.compile(rb"<LatitudeDegrees>\s{0,20}" + NUMBER + rb"\s{0,20}</LatitudeDegrees>\s{0,80}<LongitudeDegrees>\s{0,20}" + NUMBER)

Points = list[tuple[float, float]]


class Found(NamedTuple):
    points: Points
    reason: str | None = None  # why there are none, for the session's page
    final: bool = False  # the file was read to its end, so asking for it again changes nothing


def route_from(answer: bytes) -> Found:
    """The route in the file Garmin sent, or what came instead of one."""
    if not answer:
        return Found([], "Garmin sent an empty file.")
    try:
        files, kinds = _unpacked(answer)
    except (zipfile.BadZipFile, zlib.error, ValueError, EOFError, OSError, NotImplementedError, RuntimeError, *DAMAGED):
        return Found([], "The app can’t open the file Garmin sent.")
    best: Points = []
    found = Found([], f"Garmin’s file holds no recording, only {' and '.join(kinds)}.", True) if kinds else Found([], "What Garmin sent isn’t a recording.")
    for data in files:
        if data[8:12] == b".FIT":
            points, read = track(data)
            found = Found([], "Garmin’s recording of it has no route.", True) if read == 1 else Found([], f"Garmin’s file breaks off after {read:.0%}.")
        elif WRITTEN.search(data[:4000]):
            points = _written(data)
            found = Found([], "Garmin’s recording of it has no route.", True)
        else:
            continue
        best = max(best, points, key=len)
    return Found(best) if best else found


def _unpacked(answer: bytes) -> tuple[list[bytes], list[str]]:
    """What's inside, and for a zip the kinds of files, such as ".fit". Some answers aren't packed at all."""
    if answer[:2] != b"PK":
        return [_unzipped(answer)], []
    files, room = [], MOST_BYTES
    with zipfile.ZipFile(io.BytesIO(answer)) as archive:
        inside = [file for file in archive.infolist() if not file.is_dir()]
        for file in inside[:MOST_FILES]:
            if file.file_size <= room:
                room -= file.file_size
                files.append(_unzipped(archive.read(file)))
    return files, sorted({"." + file.filename.rsplit(".", 1)[-1].lower()[:8] if "." in file.filename else "a file of no kind" for file in inside})


def _unzipped(data: bytes) -> bytes:
    return zlib.decompressobj(31).decompress(data, MOST_BYTES) if data[:2] == b"\x1f\x8b" else data


def _written(text: bytes) -> Points:
    """The positions in a GPX or TCX file."""
    points = []
    for tag in GPX_POINT.findall(text):
        place = [found and float(found[1]) for found in (GPX_PLACE[b"lat"].search(tag), GPX_PLACE[b"lon"].search(tag))]
        if None not in place:
            points.append((place[0], place[1]))
    points = points or [(float(lat), float(lon)) for lat, lon in TCX_PLACE.findall(text)]
    return [(lat, lon) for lat, lon in points if abs(lat) <= 90 and abs(lon) <= 180]


def track(fit: bytes) -> tuple[Points, float]:
    """Every position in a FIT file, and how much of the file could be read, from 0 to 1."""
    points: Points = []
    start = at = 0
    end = len(fit)
    try:
        # A file can hold several recordings, one after the other.
        while fit[start + 8:start + 12] == b".FIT":
            at = start + fit[start]
            length = struct.unpack_from("<I", fit, start + 4)[0]
            # A watch that stopped halfway may not have written the length.
            end = at + length if length else len(fit) - 2
            layouts: dict[int, tuple] = {}
            while at < end:
                at = _message(fit, at, layouts, points)
            start = end + 2  # past the checksum
    except DAMAGED:
        read = min(at / max(end, len(fit)), 0.99)
        # With only the very end missing, the route is still the route.
        return (points if read > 0.9 else []), read
    return points, 1


def _message(fit: bytes, at: int, layouts: dict, points: Points) -> int:
    """Read one definition or message, and say where the next one starts."""
    head, at = fit[at], at + 1
    if head & 0x80 or not head & 0x40:
        # A message. The first bit marks the short form, with its time in the same byte.
        record, order, places, size = layouts[head >> 5 & 3 if head & 0x80 else head & 15]
        if record and LATITUDE in places and LONGITUDE in places:
            lat, lon = (struct.unpack_from(order + "i", fit, at + places[field])[0] for field in (LATITUDE, LONGITUDE))
            if NO_POSITION not in (lat, lon):
                points.append((lat * DEGREES, lon * DEGREES))
        return at + size
    order = ">" if fit[at + 1] else "<"
    number, count = struct.unpack_from(order + "HB", fit, at + 2)
    at += 5
    places, size = {}, 0
    for _ in range(count):
        places[fit[at]] = size
        size, at = size + fit[at + 1], at + 3
    if head & 0x20:  # fields an app on the watch added
        for _ in range(fit[at]):
            size, at = size + fit[at + 2], at + 3
        at += 1
    layouts[head & 15] = (number == RECORD, order, places, size)
    return at
