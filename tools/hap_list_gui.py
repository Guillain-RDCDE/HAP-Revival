#!/usr/bin/env python3
"""
HAP Manager's Spotify tab (formerly the separate program HAP List).

Rebuilds a list exported from a streaming service on the HAP, from the music on
its disk: liked songs become the player's Favourites, a playlist becomes a real
playlist. Same engine as `hap_list.py`; this is the same thing without a
command line.

Spotify no longer lets new apps read your lists, so the list comes from
Exportify, a free web page that saves a playlist as a CSV file. Click the
Exportify button, export a playlist there: the tab watches the Downloads folder
and picks the new file up by itself. "Choose…" still opens any file, and a CSV
dropped on the program's icon opens here too.

Top to bottom: the list, what to rebuild, where the catalogue comes from, then
Analyse (writes nothing to the player) and Apply. The table shows every song
with what was found for it; the missing ones are also written as a checklist
you can open. The player's address is the one on the Player tab.

Run from source:
    python tools/hap_manager.py          # the whole program
    python tools/hap_list_gui.py         # the same, opened on this tab

Blocking work (catalogue, matching, writes) runs on a worker thread that
reports through a queue; tkinter is only touched from the main thread.
Settings live in the shared `hap_sync.json`, under "spotify" (hap_settings.py).
"""

from __future__ import annotations

import contextlib
import csv
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import hap_list

import hap_library
import hap_settings
import i18n
from hap_common import API_PORT

POLL_MS = 80
DOC_URL = (
    "https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/21-playlists-and-hap-list.md"
)
EXPORTIFY_URL = "https://exportify.app"
TIMEOUT = 300.0
#: How long the Downloads folder is watched after the Exportify button.
WATCH_SECONDS = 20 * 60
WATCH_EVERY_MS = 1000

VERDICTS = ("sure", "likely", "missing")
LIST_SUFFIXES = (".csv", ".json", ".txt")


# ---------- pure helpers (tested without a display) ----------


def harvest_age(host: str) -> float | None:
    """Seconds since this player's catalogue was last read, or None if never."""
    if not host:
        return None
    try:
        return max(0.0, time.time() - hap_library.cache_path(host).stat().st_mtime)
    except OSError:
        return None


def table_rows(results: list[tuple]) -> list[tuple]:
    """One row per song: (n, verdict, title, artists, what was found on the player)."""
    rows = []
    for n, (song, verdict, track, _score) in enumerate(results, 1):
        found = ""
        if track:
            found = f"{(track.get('artist') or {}).get('name', '')} — {track.get('name', '')}"
        rows.append((n, verdict, song["title"], ", ".join(song["artists"]), found))
    return rows


def sort_rows(rows: list[tuple], column: int, descending: bool) -> list[tuple]:
    """Sort table rows by one column; numbers as numbers, text case- and accent-blind."""

    def key(row):
        v = row[column]
        return (0, v, "") if isinstance(v, (int, float)) else (1, 0, hap_list.engine._fold(str(v)))

    return sorted(rows, key=key, reverse=descending)


def open_path(path: Path) -> None:
    """Open a file with the system's default program."""
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # noqa: S606 - a local report the owner asked to open
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])  # noqa: S603, S607
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607


def downloads_dir() -> Path:
    """The Downloads folder: the one Windows says (it can be moved), else ~/Downloads."""
    if sys.platform.startswith("win"):
        with contextlib.suppress(OSError, ImportError):
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            )
            with key:
                value, _kind = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
            folder = Path(os.path.expandvars(str(value)))
            if folder.is_dir():
                return folder
    return Path.home() / "Downloads"


def looks_like_exportify(path: Path) -> bool:
    """A CSV whose header is Exportify's ("Track Name", "Artist Name(s)"...)."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            header = next(csv.reader(fh), [])
    except (OSError, UnicodeDecodeError, csv.Error):
        return False
    cols = {c.strip() for c in header}
    return "Track Name" in cols and bool(cols & {"Artist Name(s)", "Track URI"})


def new_exportify_csv(folder: Path, since: float, seen: set[str] | None = None) -> Path | None:
    """The newest Exportify CSV that appeared in `folder` at or after `since`, or None.

    Half-downloaded files are skipped: browsers write under another name
    (.crdownload, .part, .download) and rename when done, and an empty file is
    not done either. `seen` holds paths already rejected, so they are not
    reopened every second.
    """
    seen = seen if seen is not None else set()
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return None
    fresh = []
    for p in entries:
        if p.suffix.lower() != ".csv" or str(p) in seen:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_mtime + 2 < since or st.st_size == 0:
            continue
        fresh.append((st.st_mtime, p))
    for _mtime, p in sorted(fresh, reverse=True):
        if looks_like_exportify(p):
            return p
        seen.add(str(p))
    return None


def list_path_from_args(argv: list[str]) -> Path | None:
    """A list file handed over on the command line (a CSV dropped on the program's icon)."""
    for arg in argv:
        p = Path(arg)
        if not arg.startswith("-") and p.suffix.lower() in LIST_SUFFIXES and p.is_file():
            return p
    return None


# ---------- the tab ----------


def wrap_to_width(label: ttk.Label) -> None:
    """Wrap a sentence at the width it is given: translations differ in length."""
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(200, e.width - 4)), add="+")


class SpotifyTab:
    """Everything on the Spotify tab. `parent` is the tab's frame in the window.

    `host_var` is the Player tab's address; `config_path` the shared settings
    file; `show_player` brings the Player tab forward.
    """

    def __init__(
        self,
        parent: tk.Misc,
        *,
        root: tk.Tk,
        host_var: tk.StringVar,
        lang: str,
        config_path: Path,
        show_player=None,
    ) -> None:
        self.root = root
        self.parent = parent
        self.lang = lang
        self.config_path = Path(config_path)
        self._show_player = show_player
        self._i18n: list = []
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.analysis: hap_list.Analysis | None = None
        self._rows: list[tuple] = []
        self._sort = (0, False)
        self._watch_until = 0.0
        self._watch_since = 0.0
        self._watch_seen: set[str] = set()

        s = hap_settings.load_spotify(self.config_path)
        self.host_var = host_var
        self.list_var = tk.StringVar(value=s["list"])
        self.mode_var = tk.StringVar(value=s["mode"])
        self.name_var = tk.StringVar(value=s["name"])
        self.catalog_mode_var = tk.StringVar(value=s["catalog_mode"])
        self.catalog_var = tk.StringVar(value=s["catalog"])
        self.replace_var = tk.BooleanVar(value=bool(s["replace"]))
        self.status_var = tk.StringVar()
        self.summary_var = tk.StringVar()
        self.catalog_info_var = tk.StringVar()
        self.watch_var = tk.StringVar()

        self._build()
        self._retranslate()
        self.host_var.trace_add("write", lambda *_a: self._refresh_catalog_info())
        self.root.after(POLL_MS, self._poll)

    # ---------- i18n ----------

    def _T(self, key: str, **kw) -> str:
        return i18n.t(key, self.lang, **kw)

    def _reg(self, widget, key: str):
        self._i18n.append((lambda s: widget.configure(text=s), key))
        return widget

    def _retranslate(self) -> None:
        for apply_fn, key in self._i18n:
            with contextlib.suppress(tk.TclError):
                apply_fn(self._T(key))
        for col, key in zip(self.tree["columns"], self._col_keys, strict=True):
            self.tree.heading(col, text=self._T(key))
        if not self.busy and not self.status_var.get():
            self.status_var.set(self._T("list.status.ready"))
        self._refresh_catalog_info()
        if self.analysis:
            self._show_summary()
            self._fill_table()

    def _set_language(self, code: str) -> None:
        if code in i18n.CATALOGS:
            self.lang = code
            self.status_var.set("")
            self._retranslate()

    # ---------- layout ----------

    def _build(self) -> None:
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self.parent, padding=(8, 8, 8, 0))
        top.pack(fill="x")

        # The player: set on the Player tab, shown here so nobody wonders.
        f = ttk.Frame(top)
        f.pack(fill="x", **pad)
        self._reg(ttk.Label(f), "list.player_from_tab").pack(side="left")
        ttk.Label(f, textvariable=self.host_var, font=("TkDefaultFont", 10, "bold")).pack(
            side="left", padx=6
        )
        if self._show_player:
            self._reg(ttk.Button(f, command=self._show_player), "list.change_player").pack(
                side="left"
            )

        # 1. The list
        f = self._reg(ttk.LabelFrame(top, padding=6), "list.list")
        f.pack(fill="x", **pad)
        row = ttk.Frame(f)
        row.pack(fill="x")
        self.exportify_btn = self._reg(ttk.Button(row, command=self.on_exportify), "list.exportify")
        self.exportify_btn.pack(side="left")
        ttk.Entry(row, textvariable=self.list_var).pack(side="left", fill="x", expand=True, padx=6)
        self._reg(ttk.Button(row, command=self.on_choose_list), "list.choose").pack(side="left")
        help_lbl = self._reg(
            ttk.Label(f, foreground="#555", justify="left", wraplength=820), "list.exportify_help"
        )
        help_lbl.pack(fill="x", pady=(4, 0))
        wrap_to_width(help_lbl)
        ttk.Label(f, textvariable=self.watch_var, foreground="#2a6f3a").pack(anchor="w")

        # 2. What to rebuild
        f = self._reg(ttk.LabelFrame(top, padding=6), "list.rebuild")
        f.pack(fill="x", **pad)
        self._reg(
            ttk.Radiobutton(f, variable=self.mode_var, value="favorites"), "list.mode.favorites"
        ).pack(side="left")
        self._reg(
            ttk.Radiobutton(f, variable=self.mode_var, value="playlist"), "list.mode.playlist"
        ).pack(side="left", padx=(12, 4))
        ttk.Entry(f, textvariable=self.name_var, width=18).pack(side="left")
        self._reg(ttk.Checkbutton(f, variable=self.replace_var), "list.replace").pack(
            side="left", padx=8
        )

        # 3. The catalogue
        f = self._reg(ttk.LabelFrame(top, padding=6), "list.catalog")
        f.pack(fill="x", **pad)
        row = ttk.Frame(f)
        row.pack(fill="x")
        self._reg(
            ttk.Radiobutton(row, variable=self.catalog_mode_var, value="harvest"),
            "list.catalog.harvest",
        ).pack(side="left")
        ttk.Label(row, textvariable=self.catalog_info_var, foreground="#555").pack(
            side="left", padx=6
        )
        self.read_btn = self._reg(
            ttk.Button(row, command=self.on_read_catalog), "list.catalog.read"
        )
        self.read_btn.pack(side="right")
        row = ttk.Frame(f)
        row.pack(fill="x", pady=(4, 0))
        self._reg(
            ttk.Radiobutton(row, variable=self.catalog_mode_var, value="copy"),
            "list.catalog.copy",
        ).pack(side="left")
        ttk.Entry(row, textvariable=self.catalog_var).pack(
            side="left", fill="x", expand=True, padx=6
        )
        self._reg(ttk.Button(row, command=self.on_choose_catalog), "list.choose").pack(side="left")

        # 4. Actions
        f = ttk.Frame(top)
        f.pack(fill="x", **pad)
        self.analyse_btn = self._reg(ttk.Button(f, command=self.on_analyse), "list.analyse")
        self.analyse_btn.pack(side="left")
        self.apply_btn = self._reg(ttk.Button(f, command=self.on_apply), "list.apply")
        self.apply_btn.pack(side="left", padx=6)
        self.apply_btn.state(["disabled"])
        self.missing_btn = self._reg(ttk.Button(f, command=self.on_open_missing), "list.missing")
        self.missing_btn.pack(side="left")
        self.missing_btn.state(["disabled"])
        ttk.Label(f, textvariable=self.summary_var, font=("TkDefaultFont", 10, "bold")).pack(
            side="left", padx=12
        )

        # 5. Results
        body = ttk.Frame(self.parent, padding=(16, 0, 16, 8))
        body.pack(fill="both", expand=True)
        cols = ("n", "verdict", "title", "artist", "found")
        self._col_keys = (
            "list.col.n",
            "list.col.verdict",
            "list.col.title",
            "list.col.artist",
            "list.col.found",
        )
        self.tree = ttk.Treeview(body, columns=cols, show="headings", height=8)
        for i, (col, width) in enumerate(zip(cols, (40, 90, 200, 150, 180), strict=True)):
            self.tree.column(col, width=width, anchor="w", stretch=col != "n")
            self.tree.heading(col, command=lambda c=i: self._sort_by(c))
        for verdict, colour in (("sure", "#e8f5e9"), ("likely", "#fff8e1"), ("missing", "#fdecea")):
            self.tree.tag_configure(verdict, background=colour)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

        foot = ttk.Frame(self.parent, padding=(16, 0, 16, 10))
        foot.pack(fill="x")
        self.progress = ttk.Progressbar(foot, mode="determinate")
        self.progress.pack(fill="x")
        ttk.Label(foot, textvariable=self.status_var).pack(anchor="w", pady=(4, 0))

    # ---------- small UI helpers ----------

    def settings(self) -> dict:
        """What the shared settings file keeps for this tab."""
        return {
            "list": self.list_var.get().strip(),
            "mode": self.mode_var.get(),
            "name": self.name_var.get().strip(),
            "catalog_mode": self.catalog_mode_var.get(),
            "catalog": self.catalog_var.get().strip(),
            "replace": bool(self.replace_var.get()),
        }

    def save(self) -> None:
        with contextlib.suppress(OSError):
            hap_settings.save_section(self.config_path, hap_settings.SPOTIFY, self.settings())

    def _refresh_catalog_info(self) -> None:
        age = harvest_age(self.host_var.get().strip())
        if age is None:
            self.catalog_info_var.set(self._T("list.catalog.never"))
        else:
            self.catalog_info_var.set(self._T("list.catalog.age", days=int(age // 86400)))

    def _show_summary(self) -> None:
        a = self.analysis
        if not a:
            return
        self.summary_var.set(
            self._T(
                "list.summary",
                total=len(a.results),
                sure=a.counts["sure"],
                likely=a.counts["likely"],
                missing=a.counts["missing"],
                tracks=len(a.ids),
            )
        )

    def _fill_table(self) -> None:
        self.tree.delete(*self.tree.get_children())
        labels = {v: self._T(f"list.verdict.{v}") for v in VERDICTS}
        for row in self._rows:
            shown = (row[0], labels.get(row[1], row[1]), *row[2:])
            self.tree.insert("", "end", values=shown, tags=(row[1],))

    def _sort_by(self, column: int) -> None:
        same = self._sort[0] == column
        self._sort = (column, not self._sort[1] if same else False)
        self._rows = sort_rows(self._rows, *self._sort)
        self._fill_table()

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for b in (self.read_btn, self.analyse_btn):
            b.state(["disabled"] if busy else ["!disabled"])
        ready = not busy and self.analysis is not None
        self.apply_btn.state(["!disabled"] if ready else ["disabled"])
        self.missing_btn.state(["!disabled"] if ready else ["disabled"])

    def _title(self) -> str:
        return self._T("gui.app_title")

    # ---------- worker plumbing ----------

    def _emit(self, tag: str, **data) -> None:
        self.q.put((tag, data))

    def _status(self, key: str, **kw) -> None:
        self._emit("status", key=key, kw=kw)

    def _reading_status(self, kind: str, seen: int, total: int) -> None:
        """The harvest names what it reads in English, sometimes with a retry note."""
        word, _, note = kind.partition(" (retry ")
        kw = {"kind": self._T(f"list.kind.{word}")}
        if note:
            attempt, _, seconds = note.rstrip("s)").partition(", ")
            self._status("list.status.reading_retry", attempt=attempt, seconds=seconds, **kw)
        else:
            self._status("list.status.reading_kind", seen=seen, total=total, **kw)

    def _run(self, job) -> None:
        if self.busy:
            return
        self._set_busy(True)

        def wrapper():
            try:
                job()
            except hap_list.HapListError as e:
                self._emit("error", text=str(e))
            except Exception as e:
                self._emit("error", text=f"{type(e).__name__}: {e}")
            finally:
                self._emit("done")

        threading.Thread(target=wrapper, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                tag, d = self.q.get_nowait()
                self._handle(tag, d)
        except queue.Empty:
            pass
        with contextlib.suppress(tk.TclError):
            self.root.after(POLL_MS, self._poll)

    def _handle(self, tag: str, d: dict) -> None:
        if tag == "status":
            self.status_var.set(self._T(d["key"], **d["kw"]))
        elif tag == "progress":
            self.progress.configure(maximum=max(1, d["total"]), value=d["done"])
        elif tag == "analysis":
            self.analysis = d["analysis"]
            self._rows = table_rows(self.analysis.results)
            self._fill_table()
            self._show_summary()
        elif tag == "catalog":
            self._refresh_catalog_info()
        elif tag == "error":
            self.status_var.set(d["text"])
            messagebox.showerror(self._title(), d["text"])
        elif tag == "info":
            messagebox.showinfo(self._title(), self._T(d["key"], **d["kw"]))
        elif tag == "done":
            self._set_busy(False)

    def _progress(self, done: int, total: int) -> None:
        self._emit("progress", done=done, total=total)

    # ---------- the list: Exportify, the Downloads folder, a file ----------

    def load_list(self, path: str | Path, *, how: str = "list.loaded") -> None:
        """Use this file as the list (from the picker, the watcher or a drop)."""
        path = Path(path)
        self.list_var.set(str(path))
        self.name_var.set(path.stem)
        self.analysis = None
        self._rows = []
        self._fill_table()
        self.summary_var.set("")
        self._set_busy(self.busy)
        self.watch_var.set(self._T(how, name=path.name))

    def on_exportify(self) -> None:
        """Open Exportify and watch the Downloads folder for the CSV it saves."""
        webbrowser.open(EXPORTIFY_URL)
        self.start_watch()

    def start_watch(self, folder: Path | None = None, now: float | None = None) -> None:
        self._watch_folder = folder or downloads_dir()
        self._watch_since = time.time() if now is None else now
        self._watch_until = self._watch_since + WATCH_SECONDS
        self._watch_seen = set()
        self.watch_var.set(self._T("list.watching", folder=str(self._watch_folder)))
        self.root.after(WATCH_EVERY_MS, self._watch_tick)

    def stop_watch(self) -> None:
        self._watch_until = 0.0

    @property
    def watching(self) -> bool:
        return self._watch_until > 0

    def _watch_tick(self) -> None:
        if not self.watching:
            return
        if time.time() > self._watch_until:
            self.stop_watch()
            self.watch_var.set(self._T("list.watch_stopped"))
            return
        found = new_exportify_csv(self._watch_folder, self._watch_since, self._watch_seen)
        if found is not None:
            self.stop_watch()
            self.load_list(found, how="list.picked_up")
            return
        with contextlib.suppress(tk.TclError):
            self.root.after(WATCH_EVERY_MS, self._watch_tick)

    def on_choose_list(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("CSV / JSON / TXT", "*.csv *.json *.txt"), ("*", "*")]
        )
        if path:
            self.stop_watch()
            self.load_list(path)

    def on_choose_catalog(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("hdd_browse.db", "*.db"), ("*", "*")])
        if path:
            self.catalog_var.set(path)
            self.catalog_mode_var.set("copy")

    # ---------- actions ----------

    def on_read_catalog(self) -> None:
        host = self.host_var.get().strip()
        if not host:
            messagebox.showwarning(self._title(), self._T("list.err.no_host"))
            return

        def job():
            self._status("list.status.reading")
            lib = hap_library.Library(host, timeout=TIMEOUT)

            def progress(kind, seen, total):
                if total:
                    self._emit("progress", done=seen, total=total)
                self._reading_status(str(kind), seen, total)

            hap_library.save_harvest(lib.harvest(progress=progress))
            self._emit("catalog")
            self._status("list.status.read_done")

        self._run(job)

    def _inputs(self) -> tuple[str, Path, str | None] | None:
        host = self.host_var.get().strip()
        lst = self.list_var.get().strip()
        if not host:
            messagebox.showwarning(self._title(), self._T("list.err.no_host"))
            return None
        if not lst or not Path(lst).is_file():
            messagebox.showwarning(self._title(), self._T("list.err.no_list"))
            return None
        catalog = None
        if self.catalog_mode_var.get() == "copy":
            catalog = self.catalog_var.get().strip()
            if not catalog or not Path(catalog).is_file():
                messagebox.showwarning(self._title(), self._T("list.err.no_catalog"))
                return None
        return host, Path(lst), catalog

    def on_analyse(self) -> None:
        got = self._inputs()
        if not got:
            return
        host, lst, catalog = got
        name = self.name_var.get().strip() or lst.stem

        def job():
            self._status("list.status.loading")
            tracks = hap_list.load_tracks(host, API_PORT, TIMEOUT, catalog)
            self._status("list.status.matching", n=len(tracks))
            a = hap_list.analyse(lst, tracks, name)
            self._emit("analysis", analysis=a)
            self._status("list.status.analysed")

        self._run(job)

    def on_apply(self) -> None:
        a = self.analysis
        if not a:
            return
        host = self.host_var.get().strip()
        mode = self.mode_var.get()
        name = self.name_var.get().strip() or a.name
        replace = bool(self.replace_var.get())
        key = "list.confirm.favorites" if mode == "favorites" else "list.confirm.playlist"
        n = len(a.ids)
        if not messagebox.askyesno(self._title(), self._T(key, n=n, name=name)):
            return

        def job():
            if mode == "favorites":
                self._status("list.status.writing_favorites", n=n)
                code, journal = hap_list.apply_favorites(
                    host, API_PORT, TIMEOUT, a.results, progress=self._progress
                )
                if code:
                    raise hap_list.HapListError(self._T("list.err.some_failed", journal=journal))
                self._emit("info", key="list.done.favorites", kw={"journal": str(journal)})
            else:
                self._status("list.status.writing_playlist", name=name, n=n)
                count = hap_list.apply_playlist(
                    host, API_PORT, TIMEOUT, name, a.ids, replace, progress=self._progress
                )
                self._emit("info", key="list.done.playlist", kw={"name": name, "n": count})
            self._status("list.status.ready")

        self._run(job)

    def on_open_missing(self) -> None:
        if self.analysis:
            open_path(self.analysis.missing)


def main(argv: list[str] | None = None) -> int:
    """HAP List's old entry point: HAP Manager, opened on the Spotify tab."""
    import hap_manager

    args = list(sys.argv[1:] if argv is None else argv)
    return hap_manager.main(["--tab", "spotify", *args])


if __name__ == "__main__":
    raise SystemExit(main())
