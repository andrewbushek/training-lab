"""Routes from the original recordings. Every file here is made up, byte by byte."""
import gzip
import io
import random
import struct
import zipfile

import pytest

from app.garmin.fit import route_from, track

HERE = [(-48.01, -123.53), (-48.02, -123.54), (-48.03, -123.52)]  # in the South Pacific, far from any land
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


def zipped(data, name="1_ACTIVITY.fit", how=zipfile.ZIP_STORED, **more):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", how) as files:
        for title, content in {name: data, **{title.replace("_", "."): content for title, content in more.items()}}.items():
            files.writestr(title, content)
    return archive.getvalue()


def near(points, expected):
    assert [(round(lat, 5), round(lon, 5)) for lat, lon in points] == expected


@pytest.mark.parametrize("order", ["<", ">"])
def test_the_route_is_every_recorded_position(order):
    # Time, latitude, longitude, heart rate; then a lap, which has positions of its own that are not the route.
    fields = [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85), (3, 1, 2)]
    lap = layout(1, [(3, 4, 0x85), (4, 4, 0x85)], order, number=19) + b"\x01" + position(1, 2, order)
    records = [b"\x00" + struct.pack(order + "I", 1000 + index) + position(*point, order) + b"\x90" for index, point in enumerate(HERE)]
    near(track(recording(layout(0, fields, order), records[0], lap, *records[1:]))[0], HERE)


def test_short_messages_watch_app_fields_and_missing_positions_are_read_past():
    fields = [(0, 4, 0x85), (1, 4, 0x85)]
    lost = struct.pack("<ii", 0x7FFFFFFF, 0x7FFFFFFF)
    data = recording(layout(2, fields, watch_app=(4, 1)), *(bytes([0x80 | 2 << 5 | index]) + place + b"\x01\x02\x03\x04\x05" for index, place in enumerate([position(*HERE[0]), lost, position(*HERE[1])])))
    near(track(data)[0], HERE[:2])
    near(track(data + data)[0], HERE[:2] * 2)
    assert track(recording(layout(0, [(3, 1, 2)]), b"\x00\x90")) == ([], 1)


GOOD = recording(layout(0, [(0, 4, 0x85), (1, 4, 0x85)]), *(b"\x00" + position(*point) for point in HERE))
GPX = ('<?xml version="1.0"?><gpx version="1.1"><wpt lat="1" lon="2"/><trk><trkseg>' + "".join(
    f'<trkpt {first}><ele>3</ele></trkpt>' for first in (f'lat="{HERE[0][0]}" lon="{HERE[0][1]}"', f"lon='{HERE[1][1]}' lat='{HERE[1][0]}'", f'lat="{HERE[2][0]}"\n  lon="{HERE[2][1]}"')) + "</trkseg></trk></gpx>").encode()
TCX = ("<TrainingCenterDatabase><Track>" + "".join(
    f"<Trackpoint><Position><LatitudeDegrees>{lat}</LatitudeDegrees>\n <LongitudeDegrees>{lon}</LongitudeDegrees></Position></Trackpoint>" for lat, lon in HERE) + "</Track></TrainingCenterDatabase>").encode()


@pytest.mark.parametrize("answer", [
    zipped(GOOD), zipped(GOOD, "1_ACTIVITY.FIT", zipfile.ZIP_DEFLATED), GOOD, gzip.compress(GOOD),
    zipped(GPX, "1.gpx"), zipped(gzip.compress(TCX), "1.tcx.gz"), GPX, TCX,
    zipped(b"about", "read.me", part_fit=recording(layout(0, [(3, 1, 2)]), b"\x00\x50"), ride_fit=GOOD),
])
def test_every_kind_of_file_gives_its_route(answer):
    """Garmin hands back what was uploaded, and that isn't always a zip with one file from a watch."""
    found = route_from(answer)
    near(found.points, HERE)
    assert found.reason is None


@pytest.mark.parametrize("answer, reason, final", [
    (b"", "Garmin sent an empty file.", False),
    (zipped(GOOD)[:60], "The app can’t open the file Garmin sent.", False),
    (b'{"message": "try later"}', "What Garmin sent isn’t a recording.", False),
    (b"<html><body>Sorry</body></html>", "What Garmin sent isn’t a recording.", False),
    (zipped(GOOD[:30]), "Garmin’s file breaks off after 49%.", False),
    (zipped(b"hello", "notes.txt", map_kml=b"<kml/>"), "Garmin’s file holds no recording, only .kml and .txt.", True),
    (zipped(recording(layout(0, [(3, 1, 2)]), b"\x00\x50")), "Garmin’s recording of it has no route.", True),
    (b"<gpx><trk/></gpx>", "Garmin’s recording of it has no route.", True),
])
def test_without_a_route_it_says_what_came_instead(answer, reason, final):
    """Only a file that was read to its end is not worth asking for again."""
    assert route_from(answer) == ([], reason, final)


def test_damage_never_stops_a_sync_and_a_missing_end_costs_nothing():
    chance = random.Random(1)
    for answer in (zipped(GOOD), zipped(GOOD * 20, how=zipfile.ZIP_DEFLATED), gzip.compress(GOOD * 20), GOOD, GPX, TCX):
        for spot in range(len(answer)):
            route_from(answer[:spot])
            broken = bytearray(answer)
            broken[spot] = chance.randrange(256)
            route_from(bytes(broken))
    long = recording(layout(0, [(0, 4, 0x85), (1, 4, 0x85)]), *(b"\x00" + position(*HERE[index % 3]) for index in range(200)))
    assert len(track(long)[0]) == 200 and len(route_from(long[:-40]).points) in (195, 196)
    assert route_from(long[:900]).reason == "Garmin’s file breaks off after 49%."
    # Switched off before it could write how long the recording is.
    assert len(track(long[:4] + b"\0\0\0\0" + long[8:])[0]) == 200
