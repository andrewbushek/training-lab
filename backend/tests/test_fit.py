"""Routes from Garmin's original recordings. Every file here is made up, byte by byte."""
import io
import random
import struct
import zipfile

import pytest

from app.garmin.fit import track, track_from_archive

HERE = [(-38.01, -57.53), (-38.02, -57.54), (-38.03, -57.52)]
UNITS = 2**31 / 180


def layout(kind, fields, order="<", number=20, watch_app=()):
    head = 0x40 | kind | (0x20 if watch_app else 0)
    body = struct.pack(order + "BBBHB", head, 0, order == ">", number, len(fields)) + b"".join(struct.pack("BBB", *field) for field in fields)
    return body + (struct.pack("B", len(watch_app)) + b"".join(struct.pack("BBB", 0, size, 0) for size in watch_app) if watch_app else b"")


def recording(*messages):
    body = b"".join(messages)
    return struct.pack("<BBHI4sH", 14, 0x20, 2100, len(body), b".FIT", 0) + body + b"\0\0"


def position(lat, lon, order="<"):
    return struct.pack(order + "ii", round(lat * UNITS), round(lon * UNITS))


def zipped(data, name="1_ACTIVITY.fit", how=zipfile.ZIP_STORED):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", how) as files:
        files.writestr(name, data)
    return archive.getvalue()


def near(points, expected):
    assert [(round(lat, 5), round(lon, 5)) for lat, lon in points] == expected


@pytest.mark.parametrize("order", ["<", ">"])
def test_the_route_is_every_recorded_position(order):
    # Time, latitude, longitude, heart rate; then a lap, which has positions of its own that are not the route.
    fields = [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85), (3, 1, 2)]
    lap = layout(1, [(3, 4, 0x85), (4, 4, 0x85)], order, number=19) + b"\x01" + position(1, 2, order)
    records = [b"\x00" + struct.pack(order + "I", 1000 + index) + position(*point, order) + b"\x90" for index, point in enumerate(HERE)]
    near(track(recording(layout(0, fields, order), records[0], lap, *records[1:])), HERE)


def test_short_messages_watch_app_fields_and_missing_positions_are_read_past():
    fields = [(0, 4, 0x85), (1, 4, 0x85)]
    lost = struct.pack("<ii", 0x7FFFFFFF, 0x7FFFFFFF)
    data = recording(layout(2, fields, watch_app=(4, 1)), *(bytes([0x80 | 2 << 5 | index]) + place + b"\x01\x02\x03\x04\x05" for index, place in enumerate([position(*HERE[0]), lost, position(*HERE[1])])))
    near(track(data), HERE[:2])
    near(track(data + data), HERE[:2] * 2)
    assert track(recording(layout(0, [(3, 1, 2)]), b"\x00\x90")) == []


def test_a_file_that_is_missing_or_damaged_is_only_a_run_without_a_route():
    good = recording(layout(0, [(0, 4, 0x85), (1, 4, 0x85)]), *(b"\x00" + position(*point) for point in HERE))
    near(track_from_archive(zipped(good)), HERE)
    # Nothing useful came back, so it's worth asking again. A file without a recording in it is an answer.
    assert all(track_from_archive(answer) is None for answer in (b"", b"not a zip", zipped(b""), zipped(good[:5]), zipped(good)[:60]))
    assert track_from_archive(zipped(good, "notes.txt")) == [] == track_from_archive(zipped(recording(layout(0, [(3, 1, 2)]), b"\x00\x50")))
    chance = random.Random(1)
    for cut in range(len(good)):
        track_from_archive(zipped(good[:cut]))
        broken = bytearray(good)
        broken[cut] = chance.randrange(256)
        track_from_archive(zipped(bytes(broken)))
    # The way Garmin sends them, packed: damage there breaks the unpacking instead.
    packed = zipped(good * 20, how=zipfile.ZIP_DEFLATED)
    assert len(track_from_archive(packed)) == 60
    for spot in range(len(packed)):
        broken = bytearray(packed)
        broken[spot] ^= 0xFF
        track_from_archive(bytes(broken))
