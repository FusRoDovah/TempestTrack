"""Backgrounds: the picture behind the page of a title or behind the whole app, and how it is shown.

What the user chose for a title is stored with its corrections (entries.edits, key "look"), so that it is part of backups
and of the sync between devices. The background of the whole app is the setting "app_look".

Pictures are in the folder "looks". An own picture is named after its content, so it is the same file on every device. A
picture of a service is named after its address with "u" in front, and can be loaded again at any time.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from tempesttrack.core.errors import AppError, OfflineError
from tempesttrack.core.models import now
from tempesttrack.providers.http import Client
from tempesttrack.services.library import Library
from tempesttrack.services.settings import Settings
from tempesttrack.storage.database import Database

log = logging.getLogger(__name__)
Look = dict[str, Any]

SOURCES = ("off", "banner", "character", "own")
FITS = ("cover", "contain")
POSITIONS = ("center", "top", "bottom", "left", "right")
PLAIN = {"opacity": 0.55, "blur": 8, "dim": 0.35, "fit": "cover", "position": "center", "colors": True, "color": None}
SOFT_BLUR = 24  # a cover in place of a missing banner is far too small for the whole window
LOAD_LIMIT = 15_000_000
SYNC_LIMIT = 2_500_000  # one picture; the page makes own pictures smaller than this
SYNC_TOTAL = 40_000_000  # all pictures of one sync, the rest follows with the next one
KEEP_DAYS = 60
_OWN = re.compile(r"[0-9a-f]{64}\.(png|jpg|webp)")
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")


def _share(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1


def check_look(look: Any) -> Look:
    """The complete choice with every value checked. It may come from a backup or another device."""
    if not isinstance(look, dict) or look.get("source") not in SOURCES:
        raise AppError("This background is not known")
    found = {"source": look["source"], **{key: look.get(key, value) for key, value in PLAIN.items()}}
    good = (_share(found["opacity"]) and _share(found["dim"]) and type(found["blur"]) is int and 0 <= found["blur"] <= 40
            and found["fit"] in FITS and found["position"] in POSITIONS and isinstance(found["colors"], bool)
            and (found["color"] is None or isinstance(found["color"], str) and _COLOR.fullmatch(found["color"])))
    if found["source"] == "character":
        url, name = look.get("url"), look.get("name", "")
        good = good and isinstance(url, str) and url.startswith("https://") and len(url) <= 1000 and isinstance(name, str) and len(name) <= 200
        found |= {"url": url, "name": name}
    if found["source"] == "own":
        good = good and isinstance(look.get("file"), str) and bool(_OWN.fullmatch(look["file"]))
        found["file"] = look.get("file")
    if not good:
        raise AppError("This background has values that do not fit")
    return found


def _known(look: Any) -> Look | None:
    try:
        return check_look(look) if look else None
    except AppError:
        return None


class Looks:
    def __init__(self, db: Database, library: Library, settings: Settings, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self._db = db
        self._library = library
        self._settings = settings
        self._client = Client("The picture service", 0.05)
        self._failed: set[str] = set()
        self._loading = threading.Lock()

    # What is shown

    def title(self, title_id: str) -> dict[str, Any]:
        """The user's own choice for a title, and what its page shows."""
        own = self._own(title_id)
        return {"own": own, "shown": self.shown(title_id, own)}

    def _own(self, title_id: str) -> Look | None:
        self._library.card(title_id)
        return _known(json.loads(self._db.value("SELECT edits FROM entries WHERE title_id = ?", title_id)).get("look"))

    def shown(self, title_id: str, look: Look | None) -> Look | None:
        """The choice with the address of its picture. None: the title has no background of its own."""
        automatic = look is None
        if automatic:
            every = self._settings.get("title_look")
            if every == "off":
                return None
            look = {"source": "banner", **PLAIN, "colors": every == "colors"}
        if look["source"] == "off":
            return None
        if look["source"] == "own":
            file = look["file"] if (self.folder / look["file"]).is_file() else None
        elif look["source"] == "character":
            file = self._load(look["url"])
        else:
            banner = self._db.value("SELECT banner_url FROM titles WHERE id = ?", title_id)
            file = self._load(banner) if banner else None
            if not file:
                cover = self._library.card(title_id)["cover"]
                if not cover or not cover.startswith("covers/"):
                    return None
                return {**look, "src": cover, "blur": max(look["blur"], SOFT_BLUR), "automatic": automatic}
        return {**look, "src": f"looks/{file}", "automatic": automatic} if file else None

    def app(self) -> Look | None:
        look = _known(self._settings.get("app_look"))
        return {**look, "src": f"looks/{look['file']}"} if look and (self.folder / look["file"]).is_file() else None

    # Choosing

    def set_title(self, title_id: str, look: Any, picture: bytes | None = None) -> dict[str, Any]:
        """look: None for what every title gets."""
        if look is not None:
            look = self._with_picture(look, picture)
        with self._db.transaction():
            self._library.card(title_id)
            edits = json.loads(self._db.value("SELECT edits FROM entries WHERE title_id = ?", title_id))
            edits.pop("look", None)
            if look:
                edits["look"] = look
            self._db.update("entries", "title_id", title_id, {"edits": json.dumps(edits, ensure_ascii=False), "updated_at": now()})
        self._library.changed_elsewhere()
        return self.title(title_id)

    def set_app(self, look: Any, picture: bytes | None = None, title_id: str | None = None) -> Look | None:
        """The picture is always copied, so that it stays when the title or its banner changes."""
        if look is not None:
            look = self._with_picture(look, picture)
            if look["source"] != "own":
                shown = self.shown(title_id, look) if title_id else None
                if not shown:
                    raise AppError("This picture could not be loaded")
                file = self.folder.parent / shown["src"]
                look = check_look({**look, "source": "own", "blur": shown["blur"], "file": self._keep(file.read_bytes())})
        self._settings.set("app_look", look)
        return self.app()

    def _with_picture(self, look: Any, picture: bytes | None) -> Look:
        if isinstance(look, dict) and look.get("source") == "own" and picture is not None:
            look = {**look, "file": self._keep(picture)}
        look = check_look(look)
        if look["source"] == "own" and not (self.folder / look["file"]).is_file():
            raise AppError("Choose the picture again")
        return look

    # Files

    @staticmethod
    def _name(data: bytes) -> str:
        from tempest_themes import PictureError, picture_info

        try:
            kind = picture_info(data)[0]
        except PictureError as problem:
            raise AppError(f"This picture cannot be used: {problem}") from None
        return f"{hashlib.sha256(data).hexdigest()}.{kind}"

    def _keep(self, data: bytes) -> str:
        name = self._name(data)
        self._write(name, data)
        return name

    def _write(self, name: str, data: bytes) -> None:
        if (self.folder / name).is_file():
            return
        staged = self.folder / f"{name}.{threading.get_ident()}.part"
        staged.write_bytes(data)
        os.replace(staged, self.folder / name)

    def _load(self, url: str) -> str | None:
        """The file of a picture of a service, loaded if it is not here yet. None if that is not possible now."""
        from tempest_themes import PictureError, picture_info

        start = "u" + hashlib.sha256(url.encode()).hexdigest()
        with self._loading:
            for file in self.folder.glob(f"{start}.*"):
                if file.suffix != ".part":
                    os.utime(file)  # still in use, see clean()
                    return file.name
            if not self._settings.get("online") or url in self._failed or not url.startswith("https://"):
                return None
            try:
                data = self._client.fetch(url, limit=LOAD_LIMIT)
                name = f"{start}.{picture_info(data)[0]}"
            except OfflineError:
                return None
            except (AppError, PictureError) as problem:
                log.info("No background: %s", problem)
                self._failed.add(url)
                return None
            self._write(name, data)
            return name

    def _looks(self) -> list[Look]:
        stored = [json.loads(row["look"]) for row in self._db.rows(
            "SELECT json_extract(edits, '$.look') AS look FROM entries WHERE json_extract(edits, '$.look') IS NOT NULL")]
        return [look for look in map(_known, [*stored, self._settings.get("app_look")]) if look]

    def clean(self) -> None:
        """Delete own pictures that nothing uses any more, and pictures of services that were not shown for a while."""
        looks = self._looks()
        used = {look["file"] for look in looks if look["source"] == "own"}
        kept = {"u" + hashlib.sha256(look["url"].encode()).hexdigest() for look in looks if look["source"] == "character"}
        old = time.time() - KEEP_DAYS * 86400
        for file in self.folder.iterdir():
            if file.name not in used and not (file.name.startswith("u") and (file.stem in kept or file.stat().st_mtime > old)):
                file.unlink(missing_ok=True)

    # Own pictures for backups and for the user's other devices

    def own_files(self) -> list[str]:
        """Own pictures that are in use and here."""
        return sorted({look["file"] for look in self._looks() if look["source"] == "own" and (self.folder / look["file"]).is_file()})

    def missing(self, titles: dict[str, Any]) -> list[str]:
        """Own pictures of these titles (see devices/state.py) that are not here."""
        names = {look["file"] for side in titles.values() if (look := _known(side["entry"]["edits"].get("look"))) and look["source"] == "own"}
        return sorted(name for name in names if not (self.folder / name).is_file())

    def give(self, names: Any, for_sync: bool = True) -> dict[str, str]:
        found: dict[str, str] = {}
        total = 0
        for name in names if isinstance(names, list) else []:
            file = self.folder / name if isinstance(name, str) and _OWN.fullmatch(name) else None
            if not file or not file.is_file():
                continue
            size = file.stat().st_size
            if for_sync and (size > SYNC_LIMIT or total + size > SYNC_TOTAL):
                continue
            total += size
            found[name] = base64.b64encode(file.read_bytes()).decode()
        return found

    def take(self, pictures: Any) -> int:
        """Store pictures from a backup or another device. Whatever is not exactly the picture it claims to be is left out."""
        count = 0
        for name, text in pictures.items() if isinstance(pictures, dict) else ():
            try:
                if not _OWN.fullmatch(name) or (self.folder / name).is_file():
                    continue
                data = base64.b64decode(text, validate=True)
                if self._name(data) == name:
                    self._write(name, data)
                    count += 1
            except (AppError, binascii.Error, ValueError, TypeError) as problem:
                log.warning("A background picture was left out: %s", problem)
        return count
