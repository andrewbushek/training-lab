"""The helper that adds a photo of a place."""
import io
import json

import pytest
from PIL import Image

from app.domain import scenery
from scripts.add_photo import add, arguments

CREDIT = ["--title", "Pier", "--author", "Sam Example", "--license", "CC BY 4.0", "--license-url", "https://creativecommons.org/licenses/by/4.0/", "--source", "https://example.com/pier"]


@pytest.fixture()
def folder(tmp_path):
    (tmp_path / "places.json").write_text('{"neighborhoods": [], "cities": []}')
    (tmp_path / "photos.json").write_text("{}")
    return tmp_path


@pytest.fixture()
def photo(tmp_path):
    """A sideways phone photo that remembers where it was taken."""
    picture = Image.merge("RGB", [Image.linear_gradient("L").resize((2000, 1500))] * 3)
    details = Image.Exif()
    details[0x0112], details[0x010F] = 6, "PRIVATE CAMERA"
    details.get_ifd(0x8825)[1] = "N"
    picture.save(tmp_path / "IMG_1.jpg", exif=details)
    return str(tmp_path / "IMG_1.jpg")


def read(folder, name):
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))


def test_a_new_area_and_its_photo_are_ready_for_the_app(folder, photo, monkeypatch):
    add(arguments([photo, "--area", "Old Harbor", "--at", "10.0,20.0"]), folder)
    add(arguments([photo, "--area", "old harbor", "--subject", "The Pier", "--focus", "50% 40%", *CREDIT]), folder)
    add(arguments([photo, "--area", "São Tomé", "--at=-1.5,-20", "--km", "30", "--city"]), folder)
    places, photos = read(folder, "places"), read(folder, "photos")
    assert places == {"neighborhoods": [{"id": "old-harbor", "name": "Old Harbor", "lat": 10.0, "lon": 20.0, "radiusKm": 2}],
                      "cities": [{"id": "sao-tome", "name": "São Tomé", "lat": -1.5, "lon": -20.0, "radiusKm": 30.0}]}
    own, other = photos["old-harbor"]
    assert own == {"id": "old-harbor", "subject": "Old Harbor", "own": True, "focus": "50% 50%"}
    assert other["id"] == "the-pier" and other["author"] == "Sam Example" and "own" not in other
    for ident in ("old-harbor", "the-pier", "sao-tome"):
        for ending, width, most in (("", 1200, 260_000), ("-small", 320, 30_000)):
            data = (folder / f"{ident}{ending}.webp").read_bytes()
            assert len(data) < most and b"EXIF" not in data and b"PRIVATE" not in data
            assert Image.open(io.BytesIO(data)).size == (width, round(width * 2000 / 1500))  # upright again
    for name, value in (("NEIGHBORHOODS", tuple(places["neighborhoods"])), ("CITIES", tuple(places["cities"])), ("PHOTOS", photos)):
        monkeypatch.setattr(scenery, name, value)
    assert scenery.activity_scene({"startLat": 10.0, "startLon": 20.0})["place"] == "Old Harbor"


@pytest.mark.parametrize("extra, why", [
    (["--area", "Nowhere"], "say where it is"), (["--area", "Nowhere", "--at", "north"], "say where it is"),
    (["--area", "Nowhere", "--at", "95,0"], "isn't a place"), (["--area", "…", "--at", "1,1"], "isn't a place"),
    (["--area", "Old Harbor", "--at", "10,20", "--author", "Sam Example"], "needs all of"),
])
def test_what_it_refuses_changes_nothing(folder, photo, extra, why):
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    with pytest.raises(SystemExit, match=why):
        add(arguments([photo, *extra]), folder)
    assert before == {path.name: path.read_bytes() for path in folder.iterdir()}


def test_a_file_that_is_no_photo_is_refused(folder, tmp_path):
    (tmp_path / "notes.txt").write_text("not a photo")
    with pytest.raises(SystemExit, match="isn't a photo"):
        add(arguments([str(tmp_path / "notes.txt"), "--area", "Old Harbor", "--at", "10,20"]), folder)
    assert read(folder, "photos") == {}
