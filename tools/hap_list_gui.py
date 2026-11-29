#!/usr/bin/env python3
"""
HAP List — the window.

Rebuilds a list exported from a streaming service on the HAP, from the music on
its disk: liked songs become the player's Favourites, a playlist becomes a real
playlist. Same engine as `hap_list.py`; this is the same thing without a
command line.

Independent from HAP Sync on purpose: you can use one without the other. HAP
Sync only links to it (Tools menu).

One window, top to bottom: the player, the list, what to rebuild, where the
catalogue comes from, then Analyse (writes nothing to the player) and Apply.
The table shows every song with what was found for it; the missing ones are
also written as a checklist you can open.

Run from source:
    python tools/hap_list_gui.py

Blocking work (catalogue, matching, writes) runs on a worker thread that
reports through a queue; tkinter is only touched from the main thread, as in
HAP Sync. Settings persist to `hap_list.json` next to the program; the player
address is taken from HAP Sync's `hap_sync.json` when there is one.
"""

from __future__ import annotations

import contextlib
import json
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

import discover
import hap_library
import i18n
from hap_common import API_PORT

_APP_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
CONFIG_PATH = _APP_DIR / "hap_list.json"
HAP_SYNC_CONFIG = _APP_DIR / "hap_sync.json"
POLL_MS = 80
DOC_URL = (
    "https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/21-playlists-and-hap-list.md"
)
EXPORTIFY_URL = "https://exportify.app"
TIMEOUT = 300.0

VERDICTS = ("sure", "likely", "missing")


# ---------- pure helpers (tested without a display) ----------


def load_settings(path: Path | None = None, sync_path: Path | None = None) -> dict:
    """Saved settings, with the player address borrowed from HAP Sync if needed."""
    path = path or CONFIG_PATH
    sync_path = sync_path or HAP_SYNC_CONFIG
    out = {
        "host": "",
        "list": "",
        "mode": "playlist",
        "name": "",
        "catalog_mode": "harvest",
        "catalog": "",
        "replace": False,
    }
    with contextlib.suppress(OSError, ValueError):
        saved = json.loads(path.read_bytes().decode("utf-8"))
        if isinstance(saved, dict):
            out.update({k: saved[k] for k in out if k in saved})
    if not out["host"]:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            out["host"] = str(json.loads(sync_path.read_bytes().decode("utf-8")).get("host", ""))
    return out


def save_settings(settings: dict, path: Path | None = None) -> None:
    (path or CONFIG_PATH).write_bytes(
        json.dumps(settings, indent=1, ensure_ascii=False).encode("utf-8")
    )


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


# ---------- the window ----------


class App:
    def __init__(self, root: tk.Tk | None = None) -> None:
        self.root = root or tk.Tk()
        self.lang = i18n.detect_lang()
        self._i18n: list = []
        self.root.geometry("900x680")
        self.root.minsize(760, 560)
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.analysis: hap_list.Analysis | None = None
        self._rows: list[tuple] = []
        self._sort = (0, False)

        s = load_settings()
        self.host_var = tk.StringVar(value=s["host"])
        self.list_var = tk.StringVar(value=s["list"])
        self.mode_var = tk.StringVar(value=s["mode"])
        self.name_var = tk.StringVar(value=s["name"])
        self.catalog_mode_var = tk.StringVar(value=s["catalog_mode"])
        self.catalog_var = tk.StringVar(value=s["catalog"])
        self.replace_var = tk.BooleanVar(value=bool(s["replace"]))
        self.status_var = tk.StringVar()
        self.summary_var = tk.StringVar()
        self.catalog_info_var = tk.StringVar()

        self._build()
        self._retranslate()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(POLL_MS, self._poll)

    # ---------- i18n ----------

    def _T(self, key: str, **kw) -> str:
        return i18n.t(key, self.lang, **kw)

    def _reg(self, widget, key: str):
        self._i18n.append((lambda s: widget.configure(text=s), key))
        return widget

    def _retranslate(self) -> None:
        self.root.title(self._T("list.window_title"))
        for apply_fn, key in self._i18n:
            with contextlib.suppress(tk.TclError):
                apply_fn(self._T(key))
        for col, key in zip(self.tree["columns"], self._col_keys, strict=True):
            self.tree.heading(col, text=self._T(key))
        if not self.busy:
            self.status_var.set(self._T("list.status.ready"))
        self._refresh_catalog_info()
        if self.analysis:
            self._show_summary()

    def _set_language(self, code: str) -> None:
        if code in i18n.CATALOGS:
            self.lang = code
            self._retranslate()

    # ---------- layout ----------

    def _build(self) -> None:
        menubar = tk.Menu(self.root)
        lang_menu = tk.Menu(menubar, tearoff=0)
        self.lang_var = tk.StringVar(value=self.lang)
        for code, label in i18n.LANGUAGES.items():
            lang_menu.add_radiobutton(
                label=label,
                variable=self.lang_var,
                value=code,
                command=lambda c=code: self._set_language(c),
            )
        menubar.add_cascade(label="Language / Langue", menu=lang_menu)
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(
            label="HAP List — documentation", command=lambda: webbrowser.open(DOC_URL)
        )
        help_menu.add_command(label="Exportify", command=lambda: webbrowser.open(EXPORTIFY_URL))
        menubar.add_cascade(label="?", menu=help_menu)
        self.root.config(menu=menubar)

        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill="x")

        # 1. The player
        f = self._reg(ttk.LabelFrame(top, padding=6), "list.player")
        f.pack(fill="x", **pad)
        ttk.Entry(f, textvariable=self.host_var, width=18).pack(side="left")
        self.find_btn = self._reg(ttk.Button(f, command=self.on_find), "list.find")
        self.find_btn.pack(side="left", padx=6)

        # 2. The list
        f = self._reg(ttk.LabelFrame(top, padding=6), "list.list")
        f.pack(fill="x", **pad)
        ttk.Entry(f, textvariable=self.list_var).pack(side="left", fill="x", expand=True)
        self._reg(ttk.Button(f, command=self.on_choose_list), "list.choose").pack(
            side="left", padx=6
        )
        hint = self._reg(ttk.Label(f, foreground="#555", cursor="hand2"), "list.list_hint")
        hint.pack(side="left")
        hint.bind("<Button-1>", lambda _e: webbrowser.open(EXPORTIFY_URL))

        # 3. What to rebuild
        f = self._reg(ttk.LabelFrame(top, padding=6), "list.rebuild")
        f.pack(fill="x", **pad)
        self._reg(
            ttk.Radiobutton(f, variable=self.mode_var, value="favorites"), "list.mode.favorites"
        ).pack(side="left")
        self._reg(
            ttk.Radiobutton(f, variable=self.mode_var, value="playlist"), "list.mode.playlist"
        ).pack(side="left", padx=(12, 4))
        ttk.Entry(f, textvariable=self.name_var, width=24).pack(side="left")
        self._reg(ttk.Checkbutton(f, variable=self.replace_var), "list.replace").pack(
            side="left", padx=8
        )

        # 4. The catalogue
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

        # 5. Actions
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

        # 6. Results
        body = ttk.Frame(self.root, padding=(16, 0, 16, 8))
        body.pack(fill="both", expand=True)
        cols = ("n", "verdict", "title", "artist", "found")
        self._col_keys = (
            "list.col.n",
            "list.col.verdict",
            "list.col.title",
            "list.col.artist",
            "list.col.found",
        )
        self.tree = ttk.Treeview(body, columns=cols, show="headings", height=12)
        for i, (col, width) in enumerate(zip(cols, (40, 90, 240, 180, 280), strict=True)):
            self.tree.column(col, width=width, anchor="w", stretch=col != "n")
            self.tree.heading(col, command=lambda c=i: self._sort_by(c))
        for verdict, colour in (("sure", "#e8f5e9"), ("likely", "#fff8e1"), ("missing", "#fdecea")):
            self.tree.tag_configure(verdict, background=colour)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")

        foot = ttk.Frame(self.root, padding=(16, 0, 16, 10))
        foot.pack(fill="x")
        self.progress = ttk.Progressbar(foot, mode="determinate")
        self.progress.pack(fill="x")
        ttk.Label(foot, textvariable=self.status_var).pack(anchor="w", pady=(4, 0))

    # ---------- small UI helpers ----------

    def _settings(self) -> dict:
        return {
            "host": self.host_var.get().strip(),
            "list": self.list_var.get().strip(),
            "mode": self.mode_var.get(),
            "name": self.name_var.get().strip(),
            "catalog_mode": self.catalog_mode_var.get(),
            "catalog": self.catalog_var.get().strip(),
            "replace": bool(self.replace_var.get()),
        }

    def _on_close(self) -> None:
        with contextlib.suppress(OSError):
            save_settings(self._settings())
        self.root.destroy()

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
        for b in (self.find_btn, self.read_btn, self.analyse_btn):
            b.state(["disabled"] if busy else ["!disabled"])
        ready = not busy and self.analysis is not None
        self.apply_btn.state(["!disabled"] if ready else ["disabled"])
        self.missing_btn.state(["!disabled"] if ready else ["disabled"])

    # ---------- worker plumbing ----------

    def _emit(self, tag: str, **data) -> None:
        self.q.put((tag, data))

    def _status(self, key: str, **kw) -> None:
        self._emit("status", key=key, kw=kw)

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
        self.root.after(POLL_MS, self._poll)

    def _handle(self, tag: str, d: dict) -> None:
        if tag == "status":
            self.status_var.set(self._T(d["key"], **d["kw"]))
        elif tag == "progress":
            self.progress.configure(maximum=max(1, d["total"]), value=d["done"])
        elif tag == "host":
            self.host_var.set(d["ip"])
            self._refresh_catalog_info()
        elif tag == "analysis":
            self.analysis = d["analysis"]
            self._rows = table_rows(self.analysis.results)
            self._fill_table()
            self._show_summary()
        elif tag == "catalog":
            self._refresh_catalog_info()
        elif tag == "error":
            self.status_var.set(d["text"])
            messagebox.showerror(self._T("list.window_title"), d["text"])
        elif tag == "info":
            messagebox.showinfo(self._T("list.window_title"), self._T(d["key"], **d["kw"]))
        elif tag == "done":
            self._set_busy(False)

    def _progress(self, done: int, total: int) -> None:
        self._emit("progress", done=done, total=total)

    # ---------- actions ----------

    def on_choose_list(self) -> None:
        path = filedialog.askopenfilename(
            filetypes=[("CSV / JSON / TXT", "*.csv *.json *.txt"), ("*", "*")]
        )
        if path:
            self.list_var.set(path)
            if not self.name_var.get().strip():
                self.name_var.set(Path(path).stem)

    def on_choose_catalog(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("hdd_browse.db", "*.db"), ("*", "*")])
        if path:
            self.catalog_var.set(path)
            self.catalog_mode_var.set("copy")

    def on_find(self) -> None:
        def job():
            self._status("list.status.finding")
            scan = discover.find_hap(prefixes=discover.local_subnet_prefixes())
            if scan.found is None:
                raise hap_list.HapListError(self._T("list.err.not_found"))
            self._emit("host", ip=scan.found.ip)
            self._status("list.status.found", model=scan.found.model, ip=scan.found.ip)

        self._run(job)

    def on_read_catalog(self) -> None:
        host = self.host_var.get().strip()
        if not host:
            messagebox.showwarning(self._T("list.window_title"), self._T("list.err.no_host"))
            return

        def job():
            self._status("list.status.reading")
            lib = hap_library.Library(host, timeout=TIMEOUT)

            def progress(kind, seen, total):
                if total:
                    self._emit("progress", done=seen, total=total)
                self._status("list.status.reading_kind", kind=str(kind), seen=seen, total=total)

            hap_library.save_harvest(lib.harvest(progress=progress))
            self._emit("catalog")
            self._status("list.status.read_done")

        self._run(job)

    def _inputs(self) -> tuple[str, Path, str | None] | None:
        host = self.host_var.get().strip()
        lst = self.list_var.get().strip()
        if not host:
            messagebox.showwarning(self._T("list.window_title"), self._T("list.err.no_host"))
            return None
        if not lst or not Path(lst).is_file():
            messagebox.showwarning(self._T("list.window_title"), self._T("list.err.no_list"))
            return None
        catalog = None
        if self.catalog_mode_var.get() == "copy":
            catalog = self.catalog_var.get().strip()
            if not catalog or not Path(catalog).is_file():
                messagebox.showwarning(self._T("list.window_title"), self._T("list.err.no_catalog"))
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
        if not messagebox.askyesno(self._T("list.window_title"), self._T(key, n=n, name=name)):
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


def main() -> int:
    App().root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
