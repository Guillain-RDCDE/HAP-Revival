#!/usr/bin/env python3
"""
The cover editor behind the web remote's "Covers" page.

HAP Manager's Covers tab lists, in words, the albums without a cover and what
MusicBrainz found for each. The web page shows the same thing as pictures: each
album with the cover proposed for it, other choices a click away, a free search,
and any image the owner drops or pastes. This module holds that session:

    desk = CoverDesk(config_path)       # hap_sync.json, as HAP Manager writes it
    desk.start_check()                  # in the background; results stream in
    desk.snapshot()                     # what the page shows
    desk.candidates(item)               # other covers for one album
    desk.choose(item, group) / desk.set_custom(item, jpeg)
    desk.start_apply([items], "player") # embed, as the Covers tab does

The check and the apply are hap_sync's own (`audit_covers`, `apply_covers`), so
the page and the tab do exactly the same thing; HAP Manager hands its last
report over with `adopt()`.

Stdlib only.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import hap_covers
import hap_sync
import i18n

#: A cover the owner gives is refused above this size (the page sends a JPEG it
#: has already scaled down to COVER_SIDE pixels, so this only stops accidents).
MAX_CUSTOM_BYTES = 8 * 1024 * 1024


def change_lines(cfg: dict, result, lang: str, where: str = "") -> list[str]:
    """After an Apply: what changed, where, and where the full list is (the log's lines,
    the same sentences as the web page's)."""
    out = [
        "",
        i18n.t(
            "gui.log.covers_done",
            lang,
            albums=result.albums,
            files=result.files,
            failed=result.failed,
        ),
    ]
    mine, shares = hap_sync.cover_change_roots(cfg, result)
    n_mine = sum(1 for kind, _ in result.changed if kind == "files")
    n_hap = len(result.changed) - n_mine
    if n_mine:
        out.append(i18n.t("covers.changed.files", lang, n=n_mine, where=", ".join(mine)))
    if n_hap:
        out.append(i18n.t("covers.changed.player", lang, n=n_hap, where=", ".join(shares)))
    if not result.changed:
        out.append(i18n.t("covers.changed.none", lang))
    if result.backup:
        out.append(i18n.t("gui.log.covers_backup", lang, path=result.backup))
    listing = hap_sync.write_cover_changes(
        cfg,
        result,
        i18n.t("covers.changes.files", lang),
        i18n.t("covers.changes.player", lang),
    )
    if listing:
        out.append(i18n.t("covers.changed.list", lang, path=listing))
    if where == "files" and n_mine:
        out.append(i18n.t("gui.log.covers_next_sync", lang))
    return out


class DeskError(Exception):
    """A request the desk cannot do (no config, a job running, an unknown album...)."""


class CoverDesk:
    """One cover-editing session: the last check, the choices made since, one job at a time."""

    def __init__(self, config_path: str | Path | None = None) -> None:
        self.config_path = Path(config_path) if config_path else hap_sync.default_config_path()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self.report: hap_sync.CoverAudit | None = None
        self.items: list[hap_covers.AuditAlbum] = []  # the albums without a cover, in order
        self.finder: hap_covers.CoverFinder | None = None
        self.job = ""  # "" | "check" | "apply"
        self.progress: dict[str, Any] = {}
        self.outcome: dict[str, Any] = {}  # the last job's result, for the page
        self.applied: dict[int, str] = {}  # item -> "done" | "failed" | "not_local"
        self.revision = 0  # bumped on every change: the page reloads its list on it
        #: Makes the MusicBrainz client from the cache folder (tests pass a fake).
        self.finder_factory: Callable[[Path], hap_covers.CoverFinder] = hap_covers.CoverFinder
        #: Which folders the player already shows with a cover (tests pass a fake).
        self.player_index: Callable[..., dict] = hap_sync.player_cover_index

    # ---- configuration (read from disk each time: HAP Manager may change it)

    def config(self) -> dict:
        cfg = hap_sync.load_config_tolerant(self.config_path)
        cfg["_path"] = str(self.config_path.resolve())
        return cfg

    def maps(self, cfg: dict) -> list[dict]:
        return [
            m
            for m in cfg.get("maps") or []
            if not hap_sync.is_local_map(m) and m.get("share") and m.get("local")
        ]

    def availability(self) -> tuple[bool, str]:
        """(usable, reason): a player address and at least one folder sent to a share."""
        cfg = self.config()
        if not cfg.get("host"):
            return False, "no_host"
        if not self.maps(cfg):
            return False, "no_maps"
        return True, ""

    def _bump(self) -> None:
        with self._lock:
            self.revision += 1

    # ---- the check

    def adopt(self, report: hap_sync.CoverAudit) -> None:
        """Take over a check HAP Manager's Covers tab already made."""
        with self._lock:
            self.report, self.items = report, list(report.missing)
            self.finder = report.finder
            self.applied.clear()
            self.outcome = {"kind": "check"}
        self._bump()

    def start_check(self, refresh: bool = False) -> None:
        ok, why = self.availability()
        if not ok:
            raise DeskError(why)
        with self._lock:
            if self.job:
                raise DeskError("busy")
            self.job = "check"
            self._stop.clear()
            self.items, self.report = [], None
            self.applied.clear()
            self.outcome = {}
            self.progress = {"phase": "listing"}
        self._bump()
        threading.Thread(target=self._check, args=(refresh,), daemon=True).start()

    def _check(self, refresh: bool) -> None:
        cfg = self.config()
        lazy = hap_sync.LazySmb(cfg["host"])
        try:
            finder = self.finder_factory(hap_sync.cache_dir(cfg))
            with self._lock:
                self.finder = finder
            player_art = self.player_index(cfg, on_event=self._check_event)
            report = hap_sync.audit_covers(
                cfg,
                lazy,
                self.maps(cfg),
                refresh,
                on_event=self._check_event,
                should_cancel=self._stop.is_set,
                finder=finder,
                player_art=player_art,
            )
            with self._lock:
                self.report, self.items = report, list(report.missing)
                self.outcome = {"kind": "check", "stopped": self._stop.is_set()}
        except Exception as e:  # SMB down, a share gone: say so on the page
            with self._lock:
                self.outcome = {"kind": "check", "error": str(e)}
        finally:
            lazy.close()
            with self._lock:
                self.job, self.progress = "", {}
            self._bump()

    def _check_event(self, kind: str, **d: Any) -> None:
        with self._lock:
            if kind == "covers_catalogue":
                self.progress = {"phase": "listing"}
            elif kind == "cover_check":
                self.progress = {"phase": "checking", "i": d["i"], "total": d["total"]}
            elif kind == "cover_lookup":
                self.progress = {"phase": "looking", "i": d["i"], "total": d["total"]}
            elif kind == "cover_result":
                self.items.append(d["album"])  # streamed: the page shows them as they come
            elif kind == "covers_offline":
                self.outcome["offline"] = True
        self._bump()

    def stop(self) -> None:
        self._stop.set()

    # ---- one album

    def item(self, index: int) -> hap_covers.AuditAlbum:
        with self._lock:
            if not 0 <= index < len(self.items):
                raise DeskError("unknown album")
            return self.items[index]

    def _finder(self) -> hap_covers.CoverFinder:
        with self._lock:
            if self.finder is None:
                self.finder = self.finder_factory(hap_sync.cache_dir(self.config()))
            return self.finder

    def candidates(self, index: int, text: str = "") -> list[dict]:
        a = self.item(index)
        finder = self._finder()
        try:
            return finder.search(text) if text.strip() else finder.candidates(a.artist, a.album)
        except hap_covers.Offline as e:
            finder.offline = False  # the next click may find the network back
            raise DeskError("offline") from e
        except (hap_covers.Transient, hap_covers.NotFound) as e:
            raise DeskError(str(e)) from e

    def choose(self, index: int, group: str, found: str = "") -> None:
        a = self.item(index)
        finder = self._finder()
        try:
            look = finder.choose(group, found)
        except hap_covers.NotFound as e:
            raise DeskError("no_art") from e
        except hap_covers.Offline as e:
            finder.offline = False
            raise DeskError("offline") from e
        except hap_covers.Transient as e:
            raise DeskError(str(e)) from e
        with self._lock:
            a.look, a.custom, a.status, a.detail = look, None, "found", ""
            self.applied.pop(index, None)
        self._bump()

    def set_custom(self, index: int, jpeg: bytes) -> None:
        a = self.item(index)
        if not hap_covers.is_jpeg(jpeg):
            raise DeskError("not_jpeg")
        if len(jpeg) > MAX_CUSTOM_BYTES:
            raise DeskError("too_large")
        if a.status == "unsupported":
            raise DeskError("unsupported")
        with self._lock:
            a.custom, a.status, a.detail = jpeg, "custom", ""
            self.applied.pop(index, None)
        self._bump()

    def image(self, index: int) -> bytes:
        """The cover this album would get (the owner's, or the archive's 500-pixel one)."""
        a = self.item(index)
        if a.custom:
            return a.custom
        if not (a.look and a.look.image_url):
            raise DeskError("no_cover")
        try:
            return self._finder().image(a.look)
        except (hap_covers.Offline, hap_covers.Transient, hap_covers.NotFound) as e:
            raise DeskError(str(e) or "offline") from e

    # ---- applying

    def set_where(self, where: str) -> None:
        """The owner's answer to "where should the covers go?", kept in the settings
        HAP Manager reads too."""
        if where not in hap_sync.COVER_TARGETS:
            raise DeskError("where")
        hap_sync.remember_covers_choice(self.config_path, where)
        self._bump()

    def start_apply(self, indexes: list[int], where: str, lang: str = "en") -> int:
        if where not in hap_sync.COVER_TARGETS:
            raise DeskError("where")
        with self._lock:
            if self.job:
                raise DeskError("busy")
            if self.report is None:
                raise DeskError("check_first")
            chosen = [
                (i, self.items[i]) for i in dict.fromkeys(indexes) if 0 <= i < len(self.items)
            ]
            chosen = [(i, a) for i, a in chosen if a.applicable]
            if not chosen:
                raise DeskError("nothing")
            self.job = "apply"
            self._stop.clear()
            self.outcome = {}
            self.progress = {"phase": "applying", "i": 0, "total": len(chosen)}
        hap_sync.remember_covers_choice(self.config_path, where)
        self._bump()
        threading.Thread(target=self._apply, args=(chosen, where, lang), daemon=True).start()
        return len(chosen)

    def _apply(
        self, chosen: list[tuple[int, hap_covers.AuditAlbum]], where: str, lang: str = "en"
    ) -> None:
        cfg = self.config()
        lazy = hap_sync.LazySmb(cfg["host"])
        index_of = {id(a): i for i, a in chosen}
        current: list[int] = []

        def event(kind: str, **d: Any) -> None:
            with self._lock:
                if kind == "cover_album":
                    current[:] = [index_of[id(d["album"])]]
                    self.applied[current[0]] = "done"
                    self.progress = {"phase": "applying", "i": d["i"], "total": d["total"]}
                elif kind in ("cover_file_failed", "cover_album_failed") and current:
                    self.applied[current[0]] = "failed"
                elif kind == "cover_not_local" and current:
                    self.applied[current[0]] = "not_local"
            self._bump()

        report = self.report
        try:
            if report is None:  # start_apply checked it; a new check may have cleared it
                raise DeskError("check_first")
            r = hap_sync.apply_covers(
                cfg,
                lazy,
                report,
                [a for _, a in chosen],
                where,
                on_event=event,
                should_cancel=self._stop.is_set,
            )
            lines = [line for line in change_lines(cfg, r, lang, where) if line]
            with self._lock:
                self.outcome = {
                    "kind": "apply",
                    "where": where,
                    "albums": r.albums,
                    "files": r.files,
                    "failed": r.failed,
                    "backup": r.backup,
                    "stopped": self._stop.is_set(),
                    "lines": lines,
                }
        except Exception as e:  # SMB down mid-way: what was done stays done
            with self._lock:
                self.outcome = {"kind": "apply", "error": str(e)}
        finally:
            lazy.close()
            with self._lock:
                self.job, self.progress = "", {}
            self._bump()

    # ---- what the page reads

    def snapshot(self) -> dict:
        ok, why = self.availability()
        with self._lock:
            items = [self._item_json(i, a) for i, a in enumerate(self.items)]
            report = self.report
            counts = hap_covers.counts(report.albums, report.missing) if report else {}
            return {
                "available": ok,
                "reason": why,
                "job": self.job,
                "progress": dict(self.progress),
                "outcome": dict(self.outcome),
                "counts": counts,
                "checked": report is not None,
                "revision": self.revision,
                # "" until the owner has answered: the page then asks before applying.
                "where": hap_sync.covers_choice(self.config_path),
                "items": items,
            }

    def _item_json(self, i: int, a: hap_covers.AuditAlbum) -> dict:
        look = a.look
        status = a.status
        if status == "not_found" and a.detail == "no_art":
            status = "no_art"
        thumb = ""
        if a.custom:
            thumb = f"/api/covers/image?id={i}&v={self.revision}"
        elif look and look.group and a.applicable:
            thumb = hap_covers.CAA_THUMB_URL.format(id=look.group)
        formats = sorted(
            {Path(rel).suffix.lower().lstrip(".") for rel, _ in [*a.local, *a.remote]} - {""}
        )
        return {
            "id": i,
            "share": a.target,
            "folder": a.rel,
            "artist": a.artist,
            "album": a.album,
            "status": status,
            "detail": a.detail,
            "found": a.found,
            "group": look.group if look else "",
            "thumb": thumb,
            "applicable": a.applicable,
            "ticked": a.ticked_by_default,
            "tracks": max(len(a.local), len(a.remote)),
            "local": bool(a.local),
            "formats": formats,
            "applied": self.applied.get(i, ""),
        }


def wait_idle(desk: CoverDesk, timeout: float = 30.0) -> bool:
    """For tests and the CLI: block until the desk's job is over."""
    end = time.monotonic() + timeout
    while desk.job and time.monotonic() < end:
        time.sleep(0.02)
    return not desk.job
