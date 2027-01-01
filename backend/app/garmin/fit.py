"""Where a recording went, read from Garmin's original file.

The file is in FIT, Garmin's own format: definitions that say how a message is laid
out, each followed by messages in that layout. Only the position in each "record"
message is read here. Heart rate, pace and splits come from the detail read.
"""

from __future__ import annotations

import io
import struct
import zipfile
import zlib

RECORD, LATITUDE, LONGITUDE = 20, 0, 1
DEGREES = 180 / 2**31
NO_POSITION = 0x7FFFFFFF
MOST_BYTES = 40_000_000


def track_from_archive(archive: bytes) -> list[tuple[float, float]] | None:
    """The route in a zipped recording: empty when it holds no positions, None when it can't be read."""
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            recording = next((file for file in files.infolist() if file.filename.lower().endswith(".fit")), None)
            if not recording or recording.file_size > MOST_BYTES:
                return []
            fit = files.read(recording)
            return track(fit) if fit[8:12] == b".FIT" else None
    except (zipfile.BadZipFile, zlib.error, struct.error, IndexError, KeyError, ValueError, EOFError, NotImplementedError, RuntimeError):
        return None


def track(fit: bytes) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    start = 0
    # A file can hold several recordings, one after the other.
    while fit[start + 8:start + 12] == b".FIT":
        at = start + fit[start]
        end = at + struct.unpack_from("<I", fit, start + 4)[0]
        layouts: dict[int, tuple] = {}
        while at < end:
            head, at = fit[at], at + 1
            if head & 0x80 or not head & 0x40:
                # A message. The first bit marks the short form, with its time in the same byte.
                record, order, places, size = layouts[head >> 5 & 3 if head & 0x80 else head & 15]
                if record and LATITUDE in places and LONGITUDE in places:
                    lat, lon = (struct.unpack_from(order + "i", fit, at + places[field])[0] for field in (LATITUDE, LONGITUDE))
                    if NO_POSITION not in (lat, lon):
                        points.append((lat * DEGREES, lon * DEGREES))
                at += size
                continue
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
        start = end + 2  # past the checksum
    return points
