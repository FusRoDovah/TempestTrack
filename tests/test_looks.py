"""Backgrounds of titles and of the app: what is shown, own pictures, and how they reach backups and other devices."""

import base64
import hashlib
import json
import os
import struct
import time
import zlib

import pytest

from tempesttrack.api import Api
from tempesttrack.core import paths
from tempesttrack.core.errors import AppError, OfflineError
from tempesttrack.server import Server
from tempesttrack.services.backup import Backup
from tempesttrack.services.looks import Looks, check_look

from .test_devices import Device, connect, same
from .test_server import ask

BANNER = "https://media.example/banner.png"
FACE = "https://media.example/iroha.png"


def png(shade=90, width=4):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, 3, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + bytes((200, 30, shade)) * width) * 3)) + chunk(b"IEND", b""))


class Web:
    """In place of the services."""

    def __init__(self, **pages):
        self.pages = {BANNER: png(1), FACE: png(2)}
        self.asked = []

    def fetch(self, url, limit):
        self.asked.append(url)
        found = self.pages.get(url)
        if found is None:
            raise OfflineError("no internet")
        return found


@pytest.fixture
def looks(world):
    world.looks = Looks(world.db, world.library, world.settings, world.folder / "looks")
    world.looks._client = world.web = Web()
    return world.looks


def test_every_title_shows_its_banner_until_switched_off(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    found = looks.title(title)
    assert found["own"] is None and found["shown"]["automatic"] and found["shown"]["colors"]
    assert (world.folder / found["shown"]["src"]).read_bytes() == png(1)
    looks.title(title)
    assert world.web.asked == [BANNER]  # loaded once
    world.settings.set("title_look", "picture")
    assert not looks.title(title)["shown"]["colors"]
    world.settings.set("title_look", "off")
    assert looks.title(title)["shown"] is None


def test_a_cover_stands_in_for_a_missing_banner(world, looks):
    title, _ = world.library.add(world.anime())
    assert looks.title(title)["shown"] is None  # its cover is not here yet
    world.db.run("UPDATE titles SET cover_file = 'a.jpg'")
    shown = looks.title(title)["shown"]
    assert shown["src"] == "covers/a.jpg" and shown["blur"] >= 24


def test_offline_shows_only_what_is_here(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    world.settings.set("online", False)
    assert looks.title(title)["shown"] is None and world.web.asked == []
    world.settings.set("online", True)
    assert looks.title(title)["shown"]
    world.settings.set("online", False)
    assert looks.title(title)["shown"]


def test_a_broken_banner_is_not_asked_again(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    world.web.pages[BANNER] = b"<html>gone</html>"
    assert looks.title(title)["shown"] is None and looks.title(title)["shown"] is None
    assert world.web.asked == [BANNER]


def test_character_own_picture_and_none(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    found = looks.set_title(title, {"source": "character", "url": FACE, "name": "Iroha Sakayori", "blur": 12})
    assert found["own"]["name"] == "Iroha Sakayori" and (world.folder / found["shown"]["src"]).read_bytes() == png(2)
    found = looks.set_title(title, {"source": "own", "opacity": 0.8}, png(3))
    assert found["own"]["file"] == hashlib.sha256(png(3)).hexdigest() + ".png"
    found = looks.set_title(title, {**found["own"], "opacity": 0.2})  # only a slider: the picture stays
    assert found["shown"]["opacity"] == 0.2 and (world.folder / found["shown"]["src"]).read_bytes() == png(3)
    assert looks.set_title(title, {"source": "off"})["shown"] is None
    assert looks.set_title(title, None)["shown"]["automatic"]


def test_the_choice_is_no_correction_and_survives_other_edits(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    looks.set_title(title, {"source": "character", "url": FACE, "name": "Iroha"})
    world.library.update(title, {"edits": {"name": "Mine"}})
    details = world.library.details(title)
    assert details["edited"] == ["name"] and "look" not in details
    assert looks.title(title)["own"]["name"] == "Iroha"


@pytest.mark.parametrize("bad", [
    None, "own", {}, {"source": "web"}, {"source": "own"}, {"source": "own", "file": "../../library.db"},
    {"source": "own", "file": "u" + "a" * 64 + ".png"}, {"source": "character", "url": "http://x/y.png"},
    {"source": "character", "url": "file:///C:/x.png"}, {"source": "banner", "opacity": 2}, {"source": "banner", "opacity": True},
    {"source": "banner", "blur": 41}, {"source": "banner", "blur": 1.5}, {"source": "banner", "fit": "x"},
    {"source": "banner", "position": "url(x)"}, {"source": "banner", "color": "red"}, {"source": "banner", "colors": 1}])
def test_bad_choices(bad):
    with pytest.raises(AppError):
        check_look(bad)


def test_bad_pictures_and_damaged_choices(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    for data in (b"", b"<svg/>", png(width=20000)):
        with pytest.raises(AppError):
            looks.set_title(title, {"source": "own"}, data)
    with pytest.raises(AppError):
        looks.set_title(title, {"source": "own", "file": "a" * 64 + ".png"})  # not here
    world.db.run("UPDATE entries SET edits = ?", json.dumps({"look": {"source": "own", "file": "../x"}}))
    assert looks.title(title)["shown"]["automatic"]
    looks.clean()


def test_the_app_keeps_its_own_copy(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    assert looks.app() is None
    looks.set_app({"source": "banner", "dim": 0.5}, title_id=title)
    world.db.run("UPDATE titles SET banner_url = NULL")
    shown = looks.app()
    assert shown["dim"] == 0.5 and shown["source"] == "own" and (world.folder / shown["src"]).read_bytes() == png(1)
    with pytest.raises(AppError):
        looks.set_app({"source": "character", "url": "https://media.example/gone.png"}, title_id=title)
    with pytest.raises(AppError):
        world.settings.set("app_look", {"source": "banner"})
    assert looks.set_app(None) is None


def test_cleaning_keeps_what_is_used(world, looks):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    other, _ = world.library.add(world.anime("Other", external_id="2"))
    banner = looks.title(title)["shown"]["src"]
    face = looks.set_title(title, {"source": "character", "url": FACE})["shown"]["src"]
    first = looks.set_title(other, {"source": "own"}, png(5))["shown"]["src"]
    second = looks.set_title(other, {"source": "own"}, png(6))["shown"]["src"]
    app = looks.set_app({"source": "own"}, png(7))["src"]
    old = time.time() - 90 * 86400
    for file in (banner, face):
        os.utime(world.folder / file, (old, old))
    looks.clean()
    assert {f"looks/{file.name}" for file in looks.folder.iterdir()} == {face, second, app} and first != second


def test_backup_carries_own_pictures(world, looks, tmp_path):
    title, _ = world.library.add(world.anime(banner_url=BANNER))
    looks.set_title(title, {"source": "own"}, png(3))
    looks.set_app({"source": "own"}, png(4))
    data = Backup(world.db, world.library, looks).export_json()
    assert len(json.loads(data)["pictures"]) == 2
    other = Device(tmp_path / "computer", "Other")
    there = Looks(other.db, other.library, other.settings, other.folder / "looks")
    backup = Backup(other.db, other.library, there)
    backup.restore(backup.read(data), True)
    assert (other.folder / there.title(title)["shown"]["src"]).read_bytes() == png(3)
    assert (other.folder / there.app()["src"]).read_bytes() == png(4)
    other.db.close()


def test_pictures_that_lie_are_left_out(looks):
    good = hashlib.sha256(png()).hexdigest() + ".png"
    text = base64.b64encode(png()).decode()
    page = b"<html></html>"
    assert looks.take({good[:-3] + "jpg": text, "a" * 64 + ".png": text, "../x.png": text, 5: text, good: "%%", "b" * 64 + ".png": None,
                       hashlib.sha256(page).hexdigest() + ".png": base64.b64encode(page).decode()}) == 0
    assert looks.take(["x"]) == looks.take(None) == 0
    assert looks.take({good: text}) == 1 and looks.take({good: text}) == 0


@pytest.fixture
def pair(tmp_path):
    made = []
    for folder, name in (("pc", "Desk"), ("phone", "Phone")):
        one = Device(tmp_path / folder, name)
        one.looks = one.devices._looks = Looks(one.db, one.library, one.settings, one.folder / "looks")
        one.looks._client = Web()
        made.append(one)
    yield made
    for one in made:
        one.devices.close()
        one.db.close()


def test_own_pictures_go_both_ways_once(pair):
    pc, phone = pair
    here, _ = pc.library.add(pc.anime())
    there, _ = phone.library.add(phone.show())
    pc.looks.set_title(here, {"source": "own", "blur": 9}, png(11))
    phone.looks.set_title(there, {"source": "own"}, png(12))
    connect(pc, phone)
    phone.devices.sync()
    same(pc, phone)
    for one in pair:
        assert (one.folder / one.looks.title(here)["shown"]["src"]).read_bytes() == png(11)
        assert (one.folder / one.looks.title(there)["shown"]["src"]).read_bytes() == png(12)
    news = pc.news, phone.news
    phone.devices.sync()
    assert (pc.news, phone.news) == news  # nothing is sent again
    phone.looks.set_title(here, None)
    phone.devices.sync()
    same(pc, phone)
    assert pc.looks.title(here)["own"] is None


def test_a_picture_that_is_too_large_stays_here(pair, monkeypatch):
    pc, phone = pair
    title, _ = pc.library.add(pc.anime())
    pc.looks.set_title(title, {"source": "own"}, png(11))
    monkeypatch.setattr("tempesttrack.services.looks.SYNC_LIMIT", 10)
    connect(pc, phone)
    phone.devices.sync()
    found = phone.looks.title(title)
    assert found["own"]["source"] == "own" and found["shown"] is None
    same(pc, phone)


def test_calls_and_server(tmp_path):
    api = Api(tmp_path / "data", open_url=lambda url: None)
    server = Server(api, paths.resource("ui"), tmp_path / "data" / "covers")
    server.start()
    try:
        title = api.add_manual("anime", {"name": "Mine"})["id"]
        shown = api.set_look(title, {"source": "own"}, base64.b64encode(png()).decode())["shown"]
        base = server.url.rsplit("/", 1)[0]
        assert ask(f"{base}/{shown['src']}") == (200, png())
        assert ask(f"{base}/looks/../library.db")[0] == 404 and ask(f"{base}/looks/")[0] == 404
        assert api.preview_look(title, {"source": "off"}) is None
        assert api.set_app_look({"source": "banner"} | {"source": "own", "file": shown["file"]})["src"] == shown["src"] == api.app_look()["src"]
        assert api.theme_current()["backdrop"] is None
        with pytest.raises(AppError):
            api.set_look(title, {"source": "own"}, "%%")
    finally:
        server.close()
        api._close()
