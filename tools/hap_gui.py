#!/usr/bin/env python3
"""
HAP Manager — the window. One program for the Sony HAP-Z1ES / HAP-S1.

Formerly two programs, HAP Sync (this file) and HAP List (hap_list_gui.py).
The file keeps its name so `python tools/hap_gui.py`, old shortcuts and the
tests keep working; `hap_manager.py` is the entry point (it adds --selftest).

Tabs:
  - Player   : find the HAP (the last address first, then the whole network),
               its status, Wake, the SMB check and its Windows fixes, and the
               phone remote (the web UI, served from this computer).
  - Music    : the copy. Map local folders -> HAP shares (and, after them, ->
               local folders such as backup disks, each with its delete mode),
               Analyze (dry-run) then Sync; plus "check a folder" before copying
               and "compare" with the player's catalogue.
  - Covers   : count the albums whose files carry a cover, look the others up on
               MusicBrainz, tick the ones to fix, choose where, Apply.
  - Spotify  : rebuild a list exported with Exportify as a playlist or as the
               player's Favourites (hap_list_gui.SpotifyTab).
  - Repairs  : what the player's own catalogue says is wrong, and where it is.

Discovery: SSDP is intentionally not used (multicast is unreliable on
multi-homed Windows and the HAP did not answer M-SEARCH in testing);
`discover.find_hap` asks the last known address, then sweeps every real local
/24 for port 60200. Settings persist to `hap_sync.json` (see hap_settings.py):
the exact file the CLI reads, so the window and `python hap_sync.py` stay
interchangeable.

Run from source:
    pip install pysmb           # only needed for the actual transfer
    python tools/hap_manager.py

Build HAPManager.exe / HAP Manager.app (no Python needed on the target machine):
    powershell -ExecutionPolicy Bypass -File tools\build_gui.ps1
    sh tools/build_mac.sh

tkinter is stdlib (no extra dependency for the UI itself). All blocking work (SMB listing,
uploads, folder walks, the subnet scan) runs on a worker thread and reports back through a
queue, so the window never freezes — tkinter is only ever touched from the main thread.
"""

from __future__ import annotations

import contextlib
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import hap_coverdesk
import hap_list_gui
import hap_sidenav
import hap_update

import discover
import hap_client
import hap_common
import hap_companion as comp
import hap_covers
import hap_fixit
import hap_library
import hap_settings
import hap_sync as core
import i18n
import smb_doctor
from hap_common import API_PORT, SHARES, human_size


def _set_window_icon(root: tk.Tk) -> None:
    """Apply the vinyl icon to the window/taskbar, silently if missing.

    The .ico lives next to this script in source, and PyInstaller bundles it
    into the frozen exe's temp dir (sys._MEIPASS) — try both locations. macOS
    takes the icon from the .app bundle instead.
    """
    if sys.platform == "darwin":
        return
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    ico = base / "HapSync.ico"
    if not ico.exists():
        ico = Path(__file__).resolve().parent / "HapSync.ico"
    # The icon is cosmetic; never let it break startup.
    with contextlib.suppress(Exception):
        if ico.exists():
            root.iconbitmap(default=str(ico))


# Next to the program on Windows and in source, in Application Support on macOS
# (hap_settings.app_dir says why).
_APP_DIR = hap_settings.app_dir()
CONFIG_PATH = _APP_DIR / hap_settings.CONFIG_NAME
POLL_MS = 80  # how often the UI drains the worker->UI queue
GITHUB_URL = "https://github.com/Guillain-RDCDE/HAP-Revival"
RELEASES_URL = GITHUB_URL + "/releases/latest"
#: Only the Windows exe swaps itself for the new one; a signed macOS app must not.
SELF_REPLACING_EXE = sys.platform.startswith("win")


class Tip:
    """A tooltip: hover the widget, read the sentence. Explanations live here, not on screen."""

    def __init__(self, widget: tk.Widget, text_fn) -> None:
        self.widget, self.text_fn, self.win = widget, text_fn, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    def show(self, _event=None) -> None:
        if self.win is not None:
            return
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.win = tk.Toplevel(self.widget)
        self.win.wm_overrideredirect(True)
        self.win.wm_geometry(f"+{x}+{y}")
        tk.Label(
            self.win,
            text=self.text_fn(),
            justify="left",
            background="#ffffe0",
            relief="solid",
            borderwidth=1,
            wraplength=360,
            padx=6,
            pady=4,
        ).pack()

    def hide(self, _event=None) -> None:
        if self.win is not None:
            self.win.destroy()
            self.win = None


class App:
    def __init__(self, root: tk.Tk | None = None, tab: str | None = None) -> None:
        self.root = root or tk.Tk()
        saved = hap_settings.load(CONFIG_PATH).get("gui")
        lang = saved.get("lang") if isinstance(saved, dict) else None
        self.lang = i18n.detect_lang(override=lang if isinstance(lang, str) else None)
        self._i18n: list = []  # (apply_fn, key) pairs retranslated on language change
        self.root.title(self._T("gui.window_title"))
        _set_window_icon(self.root)
        self.root.geometry("1100x720")
        self.root.minsize(960, 600)

        self.q: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self._active_log: tk.Text | None = None
        self._action_widgets: list = []  # disabled while a job runs
        self._findings: list = []  # last SMB-doctor result (for the Fix button)
        self._has_fixes = False  # are there pending Windows fixes to apply?
        self._update_status: hap_update.Status | None = None  # last answer from GitHub
        self._bg_jobs = 0  # background checks still owed a queue event
        self._polling = False  # is the queue drain loop scheduled?
        self._remote = None  # (server, thread) while the phone remote runs

        # HAP List's own settings file, if there is one, joins hap_sync.json once.
        hap_settings.migrate(CONFIG_PATH)
        cfg = core.load_config_tolerant(CONFIG_PATH)
        self.host_var = tk.StringVar(value=cfg["host"])
        self.mac_var = tk.StringVar(value=cfg["mac"])
        self.status_var = tk.StringVar(value=self._T("gui.status.ready"))
        self.player_info_var = tk.StringVar()
        self.remote_var = tk.StringVar()
        self.unsupported_var = tk.BooleanVar(value=False)
        self.refresh_var = tk.BooleanVar(value=False)
        # Default OFF: the local library is the source of truth, so a normal sync faithfully
        # mirrors it — re-tagged / re-encoded ("changed") tracks MUST propagate to the HAP, no
        # exceptions. Tick this only for the rare "add without overwriting anything" case.
        self.new_only_var = tk.BooleanVar(value=False)
        # Where the covers go (Covers tab): remembered in hap_sync.json, the HAP by default.
        # Where the covers go: empty until the owner has answered (asked at the first Apply).
        self.covers_where_var = tk.StringVar(value=core.covers_choice(CONFIG_PATH))
        self._cover_report: core.CoverAudit | None = None
        self._cover_rows: dict[str, object] = {}  # tree item -> hap_covers.AuditAlbum
        self._cover_ticks: dict[str, bool] = {}
        self._cover_sort: tuple[str, bool] = ("", False)
        self._covers_refreshed = False  # the quiet refresh runs on the tab's first visit
        self.map_rows: list[dict] = []

        self._build_menu()
        self._build_footer()  # packed bottom before the notebook so it's always reserved
        self._build_tabs()

        # Seed the mapping rows from config. On a first run (no saved maps) start with the
        # two rows already wired to the two shares — the user only fills the local folders
        # once, and they persist from then on.
        for m in cfg["maps"]:
            self._add_map_row(
                m.get("local", ""),
                m.get("share", SHARES[0]),
                dest=m.get("dest", ""),
                delete=m.get("delete", "keep"),
            )
        if not self.map_rows:
            self._add_map_row("", "HAP_Internal")
            self._add_map_row("", "HAP_External")

        # Remember settings without a manual save: persist on close.
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # macOS: a file dropped on the app's icon arrives here.
        with contextlib.suppress(tk.TclError):
            self.root.createcommand("::tk::mac::OpenDocument", self._on_open_documents)
        self.show_tab(tab or ("player" if not cfg["host"] else "music"))

        # A previous update leaves HAPManager.exe.old next to the exe; tidy it, then
        # ask GitHub (cached for a day) whether a newer release exists.
        hap_update.remove_leftovers()
        self._start_update_check(interactive=False)

    # ---------- i18n plumbing ----------

    def _T(self, key: str, **kwargs) -> str:
        return i18n.t(key, self.lang, **kwargs)

    def _reg(self, widget, key: str) -> None:
        """Register a ttk/tk widget whose `text=` should follow the language, and
        set it now."""
        self._i18n.append((lambda s: widget.configure(text=s), key))
        widget.configure(text=self._T(key))

    def _reg_tab(self, nb: hap_sidenav.SideNav, tab, key: str) -> None:
        """Register a tab's title for retranslation."""
        self._i18n.append((lambda s: nb.tab(tab, text=s), key))
        nb.tab(tab, text=self._T(key))

    def _tip(self, parent: tk.Widget, key: str) -> ttk.Label:
        """A small "?" whose tooltip is the translated sentence `key`."""
        mark = ttk.Label(parent, text="?", foreground="#5a7fb5", cursor="question_arrow")
        Tip(mark, lambda: self._T(key))
        return mark

    def _retranslate(self) -> None:
        self.root.title(self._T("gui.window_title"))
        for apply_fn, key in self._i18n:
            # A widget may be destroyed (e.g. a removed mapping row).
            with contextlib.suppress(tk.TclError):
                apply_fn(self._T(key))
        # The idle status line is the one dynamic label worth resetting on switch.
        if not self.busy:
            self.status_var.set(self._T("gui.status.ready"))
        self.spotify._set_language(self.lang)

    def _set_language(self, code: str) -> None:
        if code not in i18n.CATALOGS:
            return
        self.lang = code
        if self._remote:
            self._remote[0].desktop_lang = code
        self.lang_var.set(code)
        self._retranslate()
        try:  # a remembered choice beats HAP_LANG and the OS locale next start
            gui = hap_settings.load(CONFIG_PATH).get("gui")
            if not isinstance(gui, dict):
                gui = {}
            gui["lang"] = code
            hap_settings.save_section(CONFIG_PATH, "gui", gui)
        except OSError:
            pass

    def _choose_initial_language(self) -> None:
        saved = hap_settings.load(CONFIG_PATH).get("gui") or {}
        if i18n.normalize_lang(os.getenv("HAP_LANG")):
            return
        if (
            isinstance(saved, dict)
            and isinstance(saved.get("lang"), str)
            and saved["lang"] in i18n.LANGUAGES
        ):
            return
        dialog = tk.Toplevel(self.root)
        dialog.title(self._T("gui.menu.language"))
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=22)
        frame.pack()
        ttk.Label(frame, text="HAP Manager", font="TkHeadingFont").pack(pady=(0, 10))

        def choose(code):
            self._set_language(code)
            dialog.destroy()

        for code, name in i18n.LANGUAGES.items():
            button = ttk.Button(frame, text=name, width=24, command=lambda c=code: choose(c))
            button.pack(fill="x", pady=2)
            if code == self.lang:
                button.focus_set()
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.update_idletasks()
        x = (dialog.winfo_screenwidth() - dialog.winfo_reqwidth()) // 2
        y = (dialog.winfo_screenheight() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        dialog.grab_set()
        self.root.wait_window(dialog)

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        lang_menu = tk.Menu(menubar, tearoff=0)
        self.lang_var = tk.StringVar(value=self.lang)
        for opt in i18n.language_options():
            lang_menu.add_radiobutton(
                label=opt["name"],
                value=opt["code"],
                variable=self.lang_var,
                command=lambda c=opt["code"]: self._set_language(c),
            )
        menubar.add_cascade(label=self._T("gui.menu.language"), menu=lang_menu)
        self._lang_menubar = menubar
        self._lang_menu_index = menubar.index("end")
        # Keep the cascade label itself translatable.
        self._i18n.append(
            (lambda s: menubar.entryconfigure(self._lang_menu_index, label=s), "gui.menu.language")
        )
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(
            label=self._T("gui.menu.check_updates"), command=self.on_check_updates
        )
        help_menu.add_command(label=self._T("gui.menu.about"), command=self.on_about)
        menubar.add_cascade(label=self._T("gui.menu.help"), menu=help_menu)
        help_index = menubar.index("end")
        self._i18n.append((lambda s: menubar.entryconfigure(help_index, label=s), "gui.menu.help"))
        self._i18n.append(
            (lambda s: help_menu.entryconfigure(0, label=s), "gui.menu.check_updates")
        )
        self._i18n.append((lambda s: help_menu.entryconfigure(1, label=s), "gui.menu.about"))
        help_menu.add_separator()
        help_menu.add_command(
            label=self._T("gui.menu.docs"), command=lambda: webbrowser.open(GITHUB_URL)
        )
        self._i18n.append((lambda s: help_menu.entryconfigure(3, label=s), "gui.menu.docs"))
        help_menu.add_command(
            label=self._T("gui.menu.selftest_hint"), command=self.on_selftest_hint
        )
        self._i18n.append(
            (lambda s: help_menu.entryconfigure(4, label=s), "gui.menu.selftest_hint")
        )
        self.help_menu = help_menu
        self.root.configure(menu=menubar)

    # ---------- UI construction ----------

    def _build_footer(self) -> None:
        footer = ttk.Frame(self.root)
        footer.pack(side="bottom", fill="x", padx=10, pady=(0, 6))
        link = ttk.Label(
            footer,
            text=GITHUB_URL.replace("https://", ""),
            foreground="#5a7fb5",
            cursor="hand2",
            font=("Segoe UI", 8),
        )
        link.pack(side="right")
        link.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))
        self.version_lbl = ttk.Label(footer, foreground="#888", font=("Segoe UI", 8))
        self.version_lbl.pack(side="left")
        self._i18n.append(
            (
                lambda s: self.version_lbl.configure(text=s.format(version=hap_update.VERSION)),
                "gui.footer.version",
            )
        )
        self.version_lbl.configure(text=self._T("gui.footer.version", version=hap_update.VERSION))
        # Shown only once a check has found a newer release: one click updates.
        self.update_btn = ttk.Button(footer, command=self.on_update)
        self._i18n.append((lambda s: self._refresh_update_button(), "gui.update.btn"))

    #: The symbol beside each page in the side column.
    TAB_ICONS = {
        "player": "▶",
        "music": "♫",
        "transfer": "⇅",
        "validate": "✓",
        "compare": "≡",
        "covers": "▦",
        "spotify": "♥",
        "repairs": "⚙",
    }

    def _build_tabs(self) -> None:
        """The pages, behind a column of tabs standing up on the left (hap_sidenav)."""
        nb = hap_sidenav.SideNav(self.root, title="HAP Manager", on_change=self._on_page_shown)
        nb.pack(fill="both", expand=True)
        self.notebook = nb
        self._tab_frames: dict[str, tk.Widget] = {}
        self._build_player_tab(nb)
        music = ttk.Frame(nb)
        nb.add(music, text="Music", icon=self.TAB_ICONS["music"])
        self._reg_tab(nb, music, "gui.tab.music")
        self._tab_frames["music"] = music
        with nb.group(music):
            self._build_transfer_tab(nb)
            self._build_validate_tab(nb)
            self._build_diff_tab(nb)
        self._build_covers_tab(nb)
        self._build_spotify_tab(nb)
        self._build_fix_tab(nb)

    def _on_page_shown(self, frame: tk.Widget) -> None:
        if str(frame) == str(self._tab_frames.get("covers", "")):
            self.root.after_idle(self._on_covers_shown)

    def show_tab(self, name: str) -> None:
        frame = self._tab_frames.get(name)
        if frame is not None:
            self.notebook.select(frame)

    def _build_player_tab(self, nb: hap_sidenav.SideNav) -> None:
        """Find the player, see that it answers, wake it, and start the phone remote."""
        tab = ttk.Frame(nb)
        nb.add(tab, text="Player", icon=self.TAB_ICONS["player"])
        self._reg_tab(nb, tab, "gui.tab.player")
        self._tab_frames["player"] = tab

        bar = ttk.LabelFrame(tab)
        self._reg(bar, "gui.player.box")
        bar.pack(fill="x", padx=8, pady=(8, 4))
        ip_lbl = ttk.Label(bar)
        ip_lbl.grid(row=0, column=0, padx=(8, 4), pady=6, sticky="w")
        self._reg(ip_lbl, "gui.lbl.ip")
        self.host_entry = ttk.Entry(bar, textvariable=self.host_var, width=18)
        self.host_entry.grid(row=0, column=1, pady=6, sticky="w")
        mac_lbl = ttk.Label(bar)
        mac_lbl.grid(row=0, column=2, padx=(12, 4), pady=6, sticky="w")
        self._reg(mac_lbl, "gui.lbl.mac")
        ttk.Entry(bar, textvariable=self.mac_var, width=20).grid(
            row=0, column=3, pady=6, sticky="w"
        )
        self.conn_dot = ttk.Label(bar, text="●", foreground="#888")
        self.conn_dot.grid(row=0, column=4, padx=8)

        btns = ttk.Frame(bar)
        btns.grid(row=1, column=0, columnspan=6, sticky="w", padx=4, pady=(0, 6))
        for key, cmd in (
            ("gui.conn.autodetect", self.on_autodetect),
            ("gui.conn.check", self.on_check),
            ("gui.conn.wake", self.on_wake),
            ("gui.conn.save", self.on_save_config),
        ):
            b = ttk.Button(btns, command=cmd)
            b.pack(side="left", padx=3)
            self._reg(b, key)
            self._action_widgets.append(b)
            if key == "gui.conn.autodetect":
                self.find_btn = b
        # Appears after a Check that finds fixable Windows SMB problems. Managed on its own
        # (not in _action_widgets) so it stays disabled until there is actually something to fix.
        self.fix_btn = ttk.Button(btns, command=self.on_fix, state="disabled")
        self.fix_btn.pack(side="left", padx=3)
        self._reg(self.fix_btn, "gui.conn.fix")
        self._tip(btns, "gui.player.tip").pack(side="left", padx=6)

        self.find_progress = ttk.Progressbar(tab, mode="determinate")
        self.find_progress.pack(fill="x", padx=8, pady=(4, 0))
        ttk.Label(tab, textvariable=self.status_var).pack(anchor="w", padx=8)
        ttk.Label(tab, textvariable=self.player_info_var, font=("TkDefaultFont", 11, "bold")).pack(
            anchor="w", padx=8, pady=(2, 0)
        )
        # The plain sentence shown when the player was not found.
        self.not_found_lbl = ttk.Label(tab, foreground="#b8433e", justify="left", wraplength=820)

        remote = ttk.LabelFrame(tab)
        self._reg(remote, "gui.remote.box")
        remote.pack(fill="x", padx=8, pady=6)
        row = ttk.Frame(remote)
        row.pack(fill="x", padx=4, pady=4)
        self.remote_btn = ttk.Button(row, command=self.on_remote)
        self._reg(self.remote_btn, "gui.remote.start")
        self.remote_btn.pack(side="left")
        self.remote_open_btn = ttk.Button(row, command=self.on_remote_open, state="disabled")
        self._reg(self.remote_open_btn, "gui.remote.open")
        self.remote_open_btn.pack(side="left", padx=6)
        self._tip(row, "gui.remote.tip").pack(side="left")
        ttk.Label(remote, textvariable=self.remote_var, justify="left").pack(
            anchor="w", padx=6, pady=(0, 4)
        )
        self.player_log = self._make_log(tab)

    def _build_spotify_tab(self, nb: hap_sidenav.SideNav) -> None:
        tab = ttk.Frame(nb)
        nb.add(tab, text="Spotify", icon=self.TAB_ICONS["spotify"])
        self._reg_tab(nb, tab, "gui.tab.spotify")
        self._tab_frames["spotify"] = tab
        self.spotify = hap_list_gui.SpotifyTab(
            tab,
            root=self.root,
            host_var=self.host_var,
            lang=self.lang,
            config_path=CONFIG_PATH,
            show_player=lambda: self.show_tab("player"),
        )

    def open_file(self, path: str | Path) -> bool:
        """A list file handed to the program (dropped on its icon): the Spotify tab takes it."""
        p = Path(path)
        if p.suffix.lower() not in hap_list_gui.LIST_SUFFIXES or not p.is_file():
            return False
        self.spotify.load_list(p)
        self.show_tab("spotify")
        return True

    def _on_open_documents(self, *paths) -> None:
        for path in paths:
            if self.open_file(path):
                break

    #: The Covers tab's columns, after the tick box.
    COVER_COLUMNS = ("folder", "artist", "album", "result")

    def _build_covers_tab(self, nb: hap_sidenav.SideNav) -> None:
        """The cover audit: a sentence, a checklist of the albums without a cover, where
        to put them, Apply. Tk shows no JPEG without an image library, so no thumbnails."""
        tab = ttk.Frame(nb)
        nb.add(tab, text="Covers", icon=self.TAB_ICONS["covers"])
        self._reg_tab(nb, tab, "gui.tab.covers")
        self._tab_frames["covers"] = tab
        help_lbl = ttk.Label(tab, foreground="#888", justify="left", wraplength=820)
        self._reg(help_lbl, "gui.covers.help")
        help_lbl.pack(fill="x", padx=8, pady=(8, 2))
        hap_list_gui.wrap_to_width(help_lbl)
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=4)
        b_check = ttk.Button(row, command=self.on_covers_check)
        self._reg(b_check, "gui.btn.covers_check")
        b_check.pack(side="left")
        b_visual = ttk.Button(row, command=self.on_covers_visual)
        self._reg(b_visual, "gui.btn.covers_visual")
        b_visual.pack(side="left", padx=(6, 0))
        self.covers_summary = ttk.Label(row, justify="left", wraplength=470)
        self.covers_summary.pack(side="left", padx=10)

        frame = ttk.Frame(tab)
        frame.pack(fill="both", expand=True, padx=8)
        tree = ttk.Treeview(frame, columns=("tick", *self.COVER_COLUMNS), show="headings", height=7)
        tree.heading("tick", text="✓", command=lambda: self._sort_covers("tick"))
        tree.column("tick", width=34, anchor="center", stretch=False)
        for col, width in (("folder", 180), ("artist", 130), ("album", 150), ("result", 180)):
            tree.column(col, width=width)
            tree.heading(col, command=lambda c=col: self._sort_covers(c))
            self._i18n.append((lambda s, c=col: tree.heading(c, text=s), f"gui.covers.col.{col}"))
            tree.heading(col, text=self._T(f"gui.covers.col.{col}"))
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tree.bind("<Button-1>", self._on_cover_click)
        tree.bind("<space>", lambda _e: self._toggle_cover(tree.focus()))
        self.covers_tree = tree
        hint = ttk.Label(tab, foreground="#888")
        self._reg(hint, "gui.covers.tick_hint")
        hint.pack(anchor="w", padx=8)

        where = ttk.LabelFrame(tab)
        self._reg(where, "gui.covers.where")
        where.pack(fill="x", padx=8, pady=4)
        for i, target in enumerate(core.COVER_TARGETS):
            rb = ttk.Radiobutton(
                where,
                variable=self.covers_where_var,
                value=target,
                command=self._remember_cover_where,
            )
            self._reg(rb, f"gui.covers.to_{target}")
            rb.grid(row=i, column=0, sticky="w", padx=6)
            explain = ttk.Label(where, foreground="#888")
            self._reg(explain, f"gui.covers.to_{target}_help")
            explain.grid(row=i, column=1, sticky="w", padx=6)
        actions = ttk.Frame(tab)
        actions.pack(fill="x", padx=8, pady=2)
        b_apply = ttk.Button(actions, command=self.on_covers_apply)
        self._reg(b_apply, "gui.btn.covers_apply")
        b_apply.pack(side="left")
        self.covers_stop_btn = ttk.Button(actions, command=self.on_stop, state="disabled")
        self._reg(self.covers_stop_btn, "gui.btn.stop")
        self.covers_stop_btn.pack(side="left", padx=6)
        ttk.Label(tab, textvariable=self.status_var).pack(anchor="w", padx=8)
        self._action_widgets += [b_check, b_apply]
        self.covers_log = self._make_log(tab)

    def _build_transfer_tab(self, nb: hap_sidenav.SideNav) -> None:
        tab = ttk.Frame(nb)
        nb.add(tab, text="Transfer", icon=self.TAB_ICONS["transfer"])
        self._reg_tab(nb, tab, "gui.tab.transfer")

        maps_box = ttk.LabelFrame(tab)
        self._reg(maps_box, "gui.folders_box")
        maps_box.pack(fill="x", padx=8, pady=8)
        self.maps_frame = ttk.Frame(maps_box)
        self.maps_frame.pack(fill="x", padx=4, pady=4)
        add = ttk.Button(maps_box, command=lambda: self._add_map_row())
        self._reg(add, "gui.add_folder")
        add.pack(anchor="w", padx=6, pady=(0, 6))
        self._action_widgets.append(add)

        opts = ttk.Frame(tab)
        opts.pack(fill="x", padx=8)
        cb_new = ttk.Checkbutton(opts, variable=self.new_only_var)
        self._reg(cb_new, "gui.opt.new_only")
        cb_new.pack(anchor="w")
        cb_unsup = ttk.Checkbutton(opts, variable=self.unsupported_var)
        self._reg(cb_unsup, "gui.opt.unsupported")
        cb_unsup.pack(anchor="w")
        cb_rescan = ttk.Checkbutton(opts, variable=self.refresh_var)
        self._reg(cb_rescan, "gui.opt.rescan")
        cb_rescan.pack(anchor="w")

        actions = ttk.Frame(tab)
        actions.pack(fill="x", padx=8, pady=8)
        b_plan = ttk.Button(actions, command=self.on_plan)
        self._reg(b_plan, "gui.btn.analyze")
        b_sync = ttk.Button(actions, command=self.on_sync)
        self._reg(b_sync, "gui.btn.sync")
        b_plan.pack(side="left")
        b_sync.pack(side="left", padx=6)
        self.stop_btn = ttk.Button(actions, command=self.on_stop, state="disabled")
        self._reg(self.stop_btn, "gui.btn.stop")
        self.stop_btn.pack(side="left", padx=6)
        self._action_widgets += [b_plan, b_sync]

        self.progress = ttk.Progressbar(tab, mode="determinate")
        self.progress.pack(fill="x", padx=8)
        ttk.Label(tab, textvariable=self.status_var).pack(anchor="w", padx=8, pady=(2, 4))
        self.transfer_log = self._make_log(tab)

    def _build_validate_tab(self, nb: hap_sidenav.SideNav) -> None:
        tab = ttk.Frame(nb)
        nb.add(tab, text="Validate", icon=self.TAB_ICONS["validate"])
        self._reg_tab(nb, tab, "gui.tab.validate")
        self.validate_dir = tk.StringVar()
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=8)
        folder_lbl = ttk.Label(row)
        self._reg(folder_lbl, "gui.lbl.folder")
        folder_lbl.pack(side="left")
        ttk.Entry(row, textvariable=self.validate_dir).pack(
            side="left", fill="x", expand=True, padx=6
        )
        b_browse = ttk.Button(row, command=lambda: self._pick_dir(self.validate_dir))
        self._reg(b_browse, "gui.btn.browse")
        b_val = ttk.Button(row, command=self.on_validate)
        self._reg(b_val, "gui.btn.validate")
        b_browse.pack(side="left")
        b_val.pack(side="left", padx=6)
        self._action_widgets += [b_browse, b_val]
        help_lbl = ttk.Label(tab, foreground="#888", justify="left", wraplength=700)
        self._reg(help_lbl, "gui.validate_help")
        help_lbl.pack(fill="x", padx=8, pady=(0, 4))
        hap_list_gui.wrap_to_width(help_lbl)
        self.validate_log = self._make_log(tab)

    def _build_diff_tab(self, nb: hap_sidenav.SideNav) -> None:
        tab = ttk.Frame(nb)
        nb.add(tab, text="Compare library", icon=self.TAB_ICONS["compare"])
        self._reg_tab(nb, tab, "gui.tab.compare")
        self.diff_db = tk.StringVar()
        self.diff_dir = tk.StringVar()
        r1 = ttk.Frame(tab)
        r1.pack(fill="x", padx=8, pady=(8, 2))
        db_lbl = ttk.Label(r1, width=18)
        self._reg(db_lbl, "gui.lbl.db")
        db_lbl.pack(side="left")
        ttk.Entry(r1, textvariable=self.diff_db).pack(side="left", fill="x", expand=True, padx=6)
        b_db = ttk.Button(r1, command=self._pick_db)
        self._reg(b_db, "gui.btn.browse")
        b_db.pack(side="left")
        r2 = ttk.Frame(tab)
        r2.pack(fill="x", padx=8, pady=2)
        local_lbl = ttk.Label(r2, width=18)
        self._reg(local_lbl, "gui.lbl.local_folder")
        local_lbl.pack(side="left")
        ttk.Entry(r2, textvariable=self.diff_dir).pack(side="left", fill="x", expand=True, padx=6)
        b_dir = ttk.Button(r2, command=lambda: self._pick_dir(self.diff_dir))
        self._reg(b_dir, "gui.btn.browse")
        b_dir.pack(side="left")
        b_diff = ttk.Button(tab, command=self.on_diff)
        self._reg(b_diff, "gui.btn.compare")
        b_diff.pack(anchor="w", padx=8, pady=6)
        self._action_widgets += [b_db, b_dir, b_diff]
        help_lbl = ttk.Label(tab, foreground="#888", justify="left", wraplength=700)
        self._reg(help_lbl, "gui.diff_help")
        help_lbl.pack(fill="x", padx=8, pady=(0, 4))
        hap_list_gui.wrap_to_width(help_lbl)
        self.diff_log = self._make_log(tab)

    def _build_fix_tab(self, nb: hap_sidenav.SideNav) -> None:
        """What the player's own catalog says is wrong, and where those files are.

        This is the tab that turns a report into work: pick a line, open its
        folder, or hand it straight to a tag editor. It needs two one-off scans
        first (the library over REST, the shares over SMB), so the buttons say so
        rather than failing silently.
        """
        tab = ttk.Frame(nb)
        nb.add(tab, text="Repairs", icon=self.TAB_ICONS["repairs"])
        self._reg_tab(nb, tab, "gui.tab.fix")
        self._tab_frames["repairs"] = tab

        row = ttk.Frame(tab)
        row.pack(fill="x", padx=8, pady=8)
        b_scan = ttk.Button(row, command=self.on_fix_scan)
        self._reg(b_scan, "gui.btn.fix_scan")
        b_scan.pack(side="left")
        b_local = ttk.Button(row, command=self.on_fix_scan_local)
        self._reg(b_local, "gui.btn.fix_scan_local")
        b_local.pack(side="left", padx=6)
        b_load = ttk.Button(row, command=self.on_fix_load)
        self._reg(b_load, "gui.btn.fix_load")
        b_load.pack(side="left", padx=6)
        # The combobox shows translated labels; `fix_kind` keeps the internal key,
        # so the rest of the code never sees a localised string.
        self.fix_kind = tk.StringVar(value="cover")
        self.fix_kind_label = tk.StringVar()
        self.fix_kind_box = ttk.Combobox(
            row, textvariable=self.fix_kind_label, state="readonly", width=16
        )
        self.fix_kind_box.pack(side="left", padx=(16, 0))
        self.fix_kind_box.bind("<<ComboboxSelected>>", self._on_fix_kind_pick)
        self._i18n.append((lambda _s: self._retranslate_fix_kinds(), "gui.fix.kind.cover"))
        self._retranslate_fix_kinds()
        self._action_widgets += [b_scan, b_local, b_load]

        help_lbl = ttk.Label(tab, foreground="#888", justify="left", wraplength=700)
        self._reg(help_lbl, "gui.fix_help")
        help_lbl.pack(fill="x", padx=8, pady=(0, 4))
        hap_list_gui.wrap_to_width(help_lbl)

        listrow = ttk.Frame(tab)
        listrow.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.fix_list = tk.Listbox(listrow, font=("Consolas", 9), activestyle="none")
        bar = ttk.Scrollbar(listrow, orient="vertical", command=self.fix_list.yview)
        self.fix_list.configure(yscrollcommand=bar.set)
        self.fix_list.pack(side="left", fill="both", expand=True)
        bar.pack(side="left", fill="y")
        self.fix_list.bind("<Double-Button-1>", lambda _e: self.on_fix_open())

        acts = ttk.Frame(tab)
        acts.pack(fill="x", padx=8, pady=(0, 8))
        b_open = ttk.Button(acts, command=self.on_fix_open)
        self._reg(b_open, "gui.btn.fix_open")
        b_open.pack(side="left")
        b_edit = ttk.Button(acts, command=self.on_fix_edit)
        self._reg(b_edit, "gui.btn.fix_edit")
        b_edit.pack(side="left", padx=6)
        b_copy = ttk.Button(acts, command=self.on_fix_copy)
        self._reg(b_copy, "gui.btn.fix_copy")
        b_copy.pack(side="left")
        b_html = ttk.Button(acts, command=self.on_fix_html)
        self._reg(b_html, "gui.btn.fix_html")
        b_html.pack(side="left", padx=6)

        self.fix_log = self._make_log(tab)
        self._fix_findings: list = []

    # ---- Fix tab actions ----

    FIX_KINDS = ("cover", "duplicate", "corrupt")

    def _retranslate_fix_kinds(self) -> None:
        """Refill the category box in the current language, keeping the choice."""
        labels = [self._T(f"gui.fix.kind.{k}") for k in self.FIX_KINDS]
        self.fix_kind_box.configure(values=labels)
        current = self.fix_kind.get()
        if current in self.FIX_KINDS:
            self.fix_kind_label.set(labels[self.FIX_KINDS.index(current)])

    def _on_fix_kind_pick(self, _event=None) -> None:
        labels = [self._T(f"gui.fix.kind.{k}") for k in self.FIX_KINDS]
        chosen = self.fix_kind_label.get()
        if chosen in labels:
            self.fix_kind.set(self.FIX_KINDS[labels.index(chosen)])

    def _fix_selected(self):
        """The finding under the cursor, or None (with a message) if there isn't one."""
        sel = self.fix_list.curselection()
        if not sel or not self._fix_findings:
            self._info("gui.fix.pick_one")
            return None
        return self._fix_findings[sel[0]]

    def _fix_show(self, findings: list) -> None:
        kind = self.fix_kind.get()
        self._fix_findings = [f for f in findings if f.kind == kind]
        self.fix_list.delete(0, "end")
        for f in self._fix_findings:
            mark = "?" if f.ambiguous else (" " if f.folders else "!")
            # A leading disc marks an album that also exists in a synced source
            # folder — that is the copy the buttons will open, and editing it is
            # a local write instead of an SMB1 one.
            where = "▪" if f.is_local else " "
            self.fix_list.insert("end", f"{mark}{where} {f.title[:50]:<50} {f.detail[:58]}")
        located = sum(1 for f in self._fix_findings if f.folders)
        self._log(
            self.fix_log,
            self._T(
                "gui.fix.summary",
                n=len(self._fix_findings),
                kind=self._T(f"gui.fix.kind.{kind}"),
                located=located,
            ),
        )

    def _fix_load_data(self):
        """Load the two caches. Returns (harvest, index) or (None, None)."""
        ip = self.host_var.get().strip()
        harvest = hap_library.load_harvest(ip)
        index = hap_fixit.load_index(ip)
        if harvest is None or index is None:
            missing = []
            if harvest is None:
                missing.append(self._T("gui.fix.what.harvest"))
            if index is None:
                missing.append(self._T("gui.fix.what.index"))
            self._warn("gui.fix.need_scan", what=", ".join(missing))
            return None, None
        return harvest, index

    def on_fix_load(self) -> None:
        harvest, index = self._fix_load_data()
        if harvest is None:
            return
        self._clear(self.fix_log)
        self._fix_show(hap_fixit.build_findings(harvest, index, lang=self.lang))

    def on_fix_scan(self) -> None:
        """Index the shares (a few minutes). The library harvest is separate and
        much slower, so it is not triggered from here."""
        ip = self.host_var.get().strip()
        if not ip:
            self._warn("gui.warn.enter_ip")
            return

        def job():
            self._log_t("gui.log.indexing_shares", ip=ip)

            def note(share, i, total, files):
                if i % 100 == 0 or i == total:
                    self._log_t(
                        "gui.log.index_progress", share=share, i=i, total=total, files=files
                    )

            index = hap_fixit.crawl_shares(ip, progress=note)
            hap_fixit.save_index(index)
            counts = {s: len(f) for s, f in index["shares"].items()}
            self._log_t(
                "gui.log.index_done",
                counts=", ".join(f"{share}: {n}" for share, n in counts.items()),
            )

        self._run_async(job, self.fix_log, use_progress=True)

    def on_fix_scan_local(self) -> None:
        """Index local music folders, for libraries not filed like the player's.

        Only needed when the folders you keep locally are named differently from
        the ones on the shares — otherwise the mapping on the Transfer tab
        already resolves each album directly, with nothing to scan.
        """
        ip = self.host_var.get().strip()
        roots = [m["local"] for m in self._collect_maps() if m.get("local")]
        if not roots:
            picked = filedialog.askdirectory(title=self._T("gui.btn.fix_scan_local"))
            if not picked:
                return
            roots = [picked]

        def job():
            self._log_t("gui.fix.scanning_local", what=", ".join(roots))
            index = hap_fixit.scan_local(roots)
            counts = {r: len(f) for r, f in index["roots"].items()}
            if not any(counts.values()):
                self._emit("log", line=self._T("gui.fix.local_empty"))
                return
            hap_fixit.save_local_index(index, ip or "local")
            self._emit("log", line=f"{counts}")

        self._run_async(job, self.fix_log, use_progress=True)

    def on_fix_open(self) -> None:
        """Open the album's folder — the local source copy when there is one.

        Editing the player's copy over SMB1 works but is slow, and the device
        serialises requests. The synced source folder is the same album on a
        local disk, so the edit is instant and the next Sync carries it over.
        """
        f = self._fix_selected()
        if f is None:
            return
        if not f.folders:
            self._info("gui.fix.not_located")
            return
        hap_fixit.open_folder(f.best_path)
        self._log(self.fix_log, self._fix_where(f))

    def on_fix_edit(self) -> None:
        f = self._fix_selected()
        if f is None:
            return
        if not f.folders:
            self._info("gui.fix.not_located")
            return
        used = hap_fixit.open_in_editor(f.best_path)
        if not used:
            self._warn("gui.fix.no_editor")
            return
        self._log(self.fix_log, f"{used}\n  {self._fix_where(f)}")

    def _fix_where(self, f) -> str:
        """One line saying which copy was opened, and what to do next."""
        if f.is_local:
            return f.local_path + "\n  " + self._T("gui.fix.then_sync")
        return f.path + "\n  " + self._T("gui.fix.on_player")

    def on_fix_copy(self) -> None:
        f = self._fix_selected()
        if f is None:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(f.best_path or f.title)
        self._log(self.fix_log, f.best_path or f.title)

    def on_fix_html(self) -> None:
        harvest, index = self._fix_load_data()
        if harvest is None:
            return
        target = filedialog.asksaveasfilename(
            defaultextension=".html", filetypes=[("HTML", "*.html")], initialfile="hap-to-fix.html"
        )
        if not target:
            return
        findings = hap_fixit.build_findings(harvest, index, lang=self.lang)
        with open(target, "wb") as fh:
            fh.write(
                hap_fixit.render_html(findings, self.host_var.get().strip(), self.lang).encode(
                    "utf-8"
                )
            )
        self._log(self.fix_log, self._T("gui.log.report_written", path=target))
        hap_fixit.open_folder(os.path.dirname(target) or ".")

    def _make_log(self, parent: tk.Widget) -> tk.Text:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        txt = tk.Text(
            frame,
            height=10,
            wrap="none",
            font=("Consolas", 9),
            background="#101014",
            foreground="#e8e8e8",
            insertbackground="#e8e8e8",
        )
        sb = ttk.Scrollbar(frame, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set, state="disabled")
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return txt

    #: The target box offers the two shares, then a local folder (a backup disk).
    LOCAL = "local"

    def _add_map_row(
        self, local: str = "", share: str = SHARES[0], *, dest: str = "", delete: str = "keep"
    ) -> None:
        """One line: source folder → a HAP share, or → a local folder with its delete mode.

        `share` holds the internal choice (a share name or LOCAL); the comboboxes show
        translated labels, like the Fix tab's category box, so nothing downstream ever
        sees a localised string.
        """
        row = ttk.Frame(self.maps_frame)
        row.pack(fill="x", pady=2)
        local_var = tk.StringVar(value=local)
        target = self.LOCAL if dest else (share if share in SHARES else SHARES[0])
        share_var = tk.StringVar(value=target)
        dest_var = tk.StringVar(value=dest)
        delete_var = tk.StringVar(value=delete if delete in core.DELETE_MODES else "keep")
        ttk.Entry(row, textvariable=local_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="…", width=3, command=lambda: self._pick_dir(local_var)).pack(
            side="left", padx=4
        )
        ttk.Label(row, text="→").pack(side="left")
        target_box = ttk.Combobox(row, width=14, state="readonly")
        target_box.pack(side="left", padx=4)
        dest_frame = ttk.Frame(row)
        ttk.Entry(dest_frame, textvariable=dest_var).pack(side="left", fill="x", expand=True)
        ttk.Button(dest_frame, text="…", width=3, command=lambda: self._pick_dir(dest_var)).pack(
            side="left", padx=4
        )
        delete_box = ttk.Combobox(dest_frame, width=14, state="readonly")
        delete_box.pack(side="left", padx=(0, 4))
        entry = {
            "frame": row,
            "local": local_var,
            "share": share_var,
            "dest": dest_var,
            "delete": delete_var,
            "target_box": target_box,
            "delete_box": delete_box,
            "dest_frame": dest_frame,
        }
        remove = ttk.Button(row, text="✕", width=3, command=lambda: self._remove_map_row(entry))
        remove.pack(side="left")
        entry["remove"] = remove
        target_box.bind("<<ComboboxSelected>>", lambda _e: self._on_target_pick(entry))
        delete_box.bind("<<ComboboxSelected>>", lambda _e: self._on_delete_pick(entry))
        # A trace, not just the pick handler: code (and tests) set the variable directly.
        share_var.trace_add("write", lambda *_a: self._show_row_target(entry))
        self._i18n.append((lambda _s: self._show_row_target(entry), "gui.dest.local"))
        self._show_row_target(entry)
        self.map_rows.append(entry)

    def _target_labels(self) -> list[str]:
        return [*SHARES, self._T("gui.dest.local")]

    def _delete_labels(self) -> list[str]:
        return [self._T(f"gui.delete.{mode}") for mode in core.DELETE_MODES]

    def _show_row_target(self, entry: dict) -> None:
        """Refill a row's boxes in the current language, and show the destination
        folder and delete mode only when the line goes to a local folder."""
        target = entry["share"].get()
        choices = [*SHARES, self.LOCAL]
        labels = self._target_labels()
        entry["target_box"].configure(values=labels)
        entry["target_box"].set(labels[choices.index(target)] if target in choices else "")
        deletes = self._delete_labels()
        entry["delete_box"].configure(values=deletes)
        mode = entry["delete"].get()
        entry["delete_box"].set(deletes[core.DELETE_MODES.index(mode)])
        frame = entry["dest_frame"]
        if target == self.LOCAL and not frame.winfo_manager():
            frame.pack(side="left", fill="x", expand=True, before=entry["remove"])
        elif target != self.LOCAL and frame.winfo_manager():
            frame.pack_forget()

    def _on_target_pick(self, entry: dict) -> None:
        labels = self._target_labels()
        chosen = entry["target_box"].get()
        if chosen in labels:
            entry["share"].set([*SHARES, self.LOCAL][labels.index(chosen)])

    def _on_delete_pick(self, entry: dict) -> None:
        labels = self._delete_labels()
        chosen = entry["delete_box"].get()
        if chosen in labels:
            entry["delete"].set(core.DELETE_MODES[labels.index(chosen)])

    def _remove_map_row(self, entry: dict) -> None:
        entry["frame"].destroy()
        self.map_rows.remove(entry)
        if not self.map_rows:  # always keep at least one row to fill in
            self._add_map_row()

    # ---------- small UI helpers ----------

    def _pick_dir(self, var: tk.StringVar) -> None:
        d = filedialog.askdirectory(initialdir=var.get() or os.getcwd())
        if d:
            var.set(os.path.normpath(d))

    def _pick_db(self) -> None:
        f = filedialog.askopenfilename(
            filetypes=[("HAP SQLite database", "*.db"), ("All files", "*.*")]
        )
        if f:
            self.diff_db.set(os.path.normpath(f))

    def _collect_maps(self) -> list[dict]:
        """The filled-in lines, in the shape hap_sync.json stores. A local line without
        its destination folder yet is left out (`_need_maps` says so)."""
        maps = []
        for r in self.map_rows:
            local = r["local"].get().strip()
            if not local:
                continue
            if r["share"].get() != self.LOCAL:
                maps.append({"local": local, "share": r["share"].get()})
            elif r["dest"].get().strip():
                maps.append(
                    {"local": local, "dest": r["dest"].get().strip(), "delete": r["delete"].get()}
                )
        return maps

    def _cfg(self) -> dict:
        """Build the config dict the engine expects, with _path set so the on-disk
        remote-index cache lands next to hap_sync.json — exactly like the CLI."""
        return {
            "host": self.host_var.get().strip(),
            "mac": self.mac_var.get().strip(),
            "maps": self._collect_maps(),
            "_path": str(CONFIG_PATH),
        }

    def _log(self, txt: tk.Text, line: str) -> None:
        txt.configure(state="normal")
        txt.insert("end", line + "\n")
        txt.see("end")
        txt.configure(state="disabled")

    def _clear(self, txt: tk.Text) -> None:
        txt.configure(state="normal")
        txt.delete("1.0", "end")
        txt.configure(state="disabled")

    # ---------- worker plumbing ----------

    def _emit(self, tag: str, **data) -> None:
        """Called from the worker thread — never touches tkinter directly."""
        self.q.put((tag, data))

    def _run_async(self, target, log_widget: tk.Text, *, use_progress: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        self.stop_event.clear()
        self._active_log = log_widget
        self._clear(log_widget)
        if use_progress:
            # Pulse an indeterminate bar until we know a file count — so a multi-minute
            # SMB listing never looks frozen. progmax later flips it to a real gauge.
            self.progress.configure(mode="indeterminate")
            self.progress.start(60)
            self.status_var.set(self._T("gui.status.working"))
        self._set_busy(True)

        def runner():
            try:
                target()
            except core.SmbError as e:
                self._emit("error", msg=str(e))
            except Exception as e:
                self._emit("error", msg=f"{type(e).__name__}: {e}")
            finally:
                self._emit("finished")

        threading.Thread(target=runner, daemon=True).start()
        self._schedule_poll()

    def _schedule_poll(self) -> None:
        """Start the queue drain loop if it is not already running."""
        if not self._polling:
            self._polling = True
            self.root.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        try:
            while True:
                tag, d = self.q.get_nowait()
                self._dispatch(tag, d)
        except queue.Empty:
            pass
        if self.busy or self._bg_jobs > 0:
            self.root.after(POLL_MS, self._poll)
        else:
            self._polling = False

    def _dispatch(self, tag: str, d: dict) -> None:  # noqa: C901 - one branch per worker message tag
        if tag == "log" and self._active_log is not None:
            self._log(self._active_log, d["line"])
        elif tag == "status":
            self.status_var.set(d["text"])
        elif tag == "progmax":
            self.progress.stop()  # leave indeterminate-pulse mode for a real gauge
            self.progress.configure(mode="determinate", value=0, maximum=max(1, d["total"]))
        elif tag == "progress":
            self.progress.configure(value=d["value"])
        elif tag == "wake_result":
            if self.host_var.get().strip() != d["ip"] or self.stop_event.is_set():
                return
            key = "web.power.active" if d["active"] else "gui.log.wake_unconfirmed"
            self.status_var.set(self._T(key))
            self._log(self.player_log, self._T(key))
            if d["active"]:
                self.conn_dot.configure(foreground="#3c3")
                if d["mac"] and not self.mac_var.get().strip():
                    self.mac_var.set(d["mac"])
                    with contextlib.suppress(OSError):
                        hap_settings.remember_player(CONFIG_PATH, d["ip"], d["mac"])
        elif tag == "conn":
            self.conn_dot.configure(foreground="#3c3" if d["ok"] else "#c33")
        elif tag == "fixstate":
            self._has_fixes = d["has"]
            self._findings = d["findings"]
            if not self.busy:
                self.fix_btn.configure(state="normal" if self._has_fixes else "disabled")
        elif tag == "findprog":
            self.find_progress.configure(maximum=max(1, d["total"]), value=d["done"])
        elif tag == "notfound":
            self._show_not_found(d["text"])
        elif tag == "player":
            self.player_info_var.set(d["text"])
        elif tag == "fill":
            if d.get("ip"):
                self.host_var.set(d["ip"])
            if d.get("mac"):
                self.mac_var.set(d["mac"])
        elif tag == "error":
            if self._active_log is not None:
                self._log(self._active_log, f"⚠ {d['msg']}")
            messagebox.showerror(self._T("gui.app_title"), d["msg"])
        elif tag == "finished":
            self.busy = False
            self._set_busy(False)
            self.progress.stop()  # halt any pulse animation
            self.progress.configure(mode="determinate", value=0)
            self.find_progress.configure(value=0)
        elif tag == "update":
            self._bg_jobs = max(0, self._bg_jobs - 1)
            self._on_update_status(d["status"], d["interactive"])
        elif tag == "updated":
            self._on_updated(d["result"], d["version"])
        elif tag == "update_failed":
            messagebox.showerror(
                self._T("gui.app_title"), self._T("gui.update.failed", err=d["err"], url=d["url"])
            )
        elif tag == "covers_report":
            self._show_cover_report(d["report"])

    def _show_not_found(self, text: str) -> None:
        """The plain sentence under the address box; gone when there is nothing to say."""
        self.not_found_lbl.configure(text=text)
        if text and not self.not_found_lbl.winfo_manager():
            self.not_found_lbl.pack(anchor="w", padx=8, pady=(2, 0), after=self.find_progress)
            self.player_info_var.set("")
            self.host_entry.focus_set()
        elif not text and self.not_found_lbl.winfo_manager():
            self.not_found_lbl.pack_forget()

    def _set_busy(self, busy: bool) -> None:
        for w in self._action_widgets:
            with contextlib.suppress(tk.TclError):
                w.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self.covers_stop_btn.configure(state="normal" if busy else "disabled")
        # The Fix button has its own enable rule: only when a check found pending fixes.
        self.fix_btn.configure(state="normal" if (not busy and self._has_fixes) else "disabled")

    # ---------- pre-flight ----------

    def _need_host(self) -> bool:
        if not self.host_var.get().strip():
            self._warn("gui.warn.enter_ip")
            return False
        return True

    def _need_pysmb(self) -> bool:
        try:
            import smb  # noqa: F401

            return True
        except ImportError:
            messagebox.showerror(self._T("gui.app_title"), self._T("gui.msg.pysmb_needed"))
            return False

    def _need_maps(self) -> bool:
        def lacks_dest(r: dict) -> bool:
            return r["share"].get() == self.LOCAL and not r["dest"].get().strip()

        if any(r["local"].get().strip() and lacks_dest(r) for r in self.map_rows):
            self._warn("gui.warn.choose_dest")
            return False
        if not self._collect_maps():
            self._warn("gui.warn.add_folder")
            return False
        return True

    def _warn(self, key: str, **kwargs) -> None:
        messagebox.showwarning(self._T("gui.app_title"), self._T(key, **kwargs))

    def _info(self, key: str, **kwargs) -> None:
        messagebox.showinfo(self._T("gui.app_title"), self._T(key, **kwargs))

    def _log_t(self, key: str, **kwargs) -> None:
        """Emit one translated line to the active log (worker-thread safe)."""
        self._emit("log", line=self._T(key, **kwargs))

    def _status_t(self, key: str, **kwargs) -> None:
        self._emit("status", text=self._T(key, **kwargs))

    # ---------- button handlers ----------

    def on_save_config(self) -> None:
        try:
            core.save_config(
                CONFIG_PATH,
                self.host_var.get().strip(),
                self.mac_var.get().strip(),
                self._collect_maps(),
            )
            self._info("gui.msg.config_saved", path=CONFIG_PATH)
        except OSError as e:
            messagebox.showerror(
                self._T("gui.app_title"), self._T("gui.msg.config_save_failed", err=e)
            )

    def _persist(self) -> None:
        """Silently remember the current host / MAC / folders so they're pre-filled next
        time. Called on Analyze, Sync and on close — no dialog, no manual save needed.
        Skips writing when there's nothing worth saving (fresh, untouched window)."""
        host, maps = self.host_var.get().strip(), self._collect_maps()
        if not host and not maps:
            return
        # Best-effort; the explicit Save config button surfaces real errors.
        with contextlib.suppress(OSError):
            core.save_config(
                CONFIG_PATH,
                host,
                self.mac_var.get().strip(),
                maps,
            )

    def _on_close(self) -> None:
        self._persist()
        self.spotify.save()
        self._stop_remote()
        self.root.destroy()

    def on_autodetect(self) -> None:
        """Find the HAP on the LAN and fill IP + MAC ("Find the player").

        `discover.find_hap` asks the address in the box first (the last one that
        worked), then sweeps every real local /24 for the API port, twice if
        need be, and confirms each candidate with getSystemInformation (which
        also yields the MAC; ARP is the fallback). The address found is saved
        at once, so the next start begins with it.
        """
        last = self.host_var.get().strip()

        def job():
            self._emit("notfound", text="")
            prefixes = discover.local_subnet_prefixes()
            if not prefixes and not last:
                self._emit("notfound", text=self._T("gui.player.not_found"))
                self._log_t("gui.log.net.no_interface")
                return
            self._status_t("gui.conn.detecting")
            if last:
                self._log_t("gui.log.net.trying_last", ip=last)
            self._log_t(
                "gui.log.net.scanning",
                port=API_PORT,
                subnets=", ".join(p + "0/24" for p in prefixes) or "—",
            )

            def progress(done: int, total: int) -> None:
                self._emit("findprog", done=done, total=total)
                self._status_t("gui.conn.progress", done=done, total=total)

            scan = discover.find_hap(
                prefixes=prefixes,
                last_known=last,
                on_progress=progress,
                on_candidates=lambda hosts: self._log_t(
                    "gui.log.net.candidates", hosts=", ".join(hosts)
                ),
            )
            found = scan.found
            if found is None:
                self._emit("conn", ok=False)
                self._status_t("gui.conn.not_found")
                if scan.blocked:
                    sentence = self._T("gui.player.blocked_mac")
                else:
                    sentence = self._T("gui.player.not_found")
                    key = "gui.log.net.not_a_hap" if scan.candidates else "gui.log.net.no_answer"
                    self._log_t(key, port=API_PORT)
                self._emit("notfound", text=sentence)
                self._emit("log", line=sentence)
                return
            self._emit("fill", ip=found.ip, mac=found.mac)
            self._emit("conn", ok=True)
            with contextlib.suppress(OSError):
                hap_settings.remember_player(CONFIG_PATH, found.ip, found.mac)
            summary = self._T("gui.log.net.detected", model=found.model, ip=found.ip) + (
                self._T("gui.log.net.mac", mac=found.mac)
                if found.mac
                else self._T("gui.log.net.no_mac")
            )
            self._emit("status", text=summary)
            self._emit("player", text=self._T("gui.player.found", model=found.model, ip=found.ip))
            self._emit("log", line=summary + "  —  " + self._T("gui.log.net.remembered"))

        self._run_async(job, self.player_log)

    #: "Find the player" under its Player-tab name.
    on_find = on_autodetect

    def on_check(self) -> None:
        if not self._need_host():
            return
        host = self.host_var.get().strip()

        def job():
            self._log_t("gui.log.check.start", host=host)
            findings = smb_doctor.diagnose(host)
            for line in smb_doctor.format_report(findings):
                self._emit("log", line=line)
            s = smb_doctor.summary(findings)
            # The dot reflects whether *our* transfer will work (the pysmb probe), the thing
            # that actually matters for this app — not the native-Windows-only knobs.
            self._emit("conn", ok=s["transfer_ok"])
            self._emit("log", line="")
            self._log_t("gui.log.check.works" if s["transfer_ok"] else "gui.log.check.broken")
            if s["fixable"]:
                self._log_t("gui.log.check.fixable", n=s["fixable"])
            self._emit("fixstate", has=bool(s["fixable"]), findings=findings)

        self._run_async(job, self.player_log)

    def on_fix(self) -> None:
        if self.busy or not self._has_fixes:
            return
        fixes = smb_doctor.pending_fixes(self._findings)
        detail = "\n".join(f"• {f.title}" for f in fixes)
        prompt = self._T("gui.fix_access.prompt", n=len(fixes), detail=detail)
        if any(f.needs_admin for f in fixes):
            prompt += "\n\n" + self._T("gui.fix_access.uac")
        if not messagebox.askyesno(self._T("gui.fix_access.title"), prompt):
            return
        findings = self._findings
        host = self.host_var.get().strip()  # read on the main thread, not in the job

        def job():
            self._log_t("gui.log.fix.applying")
            _changed, msg = smb_doctor.apply_fixes(
                findings, on_log=lambda line: self._emit("log", line=line)
            )
            self._emit("log", line=msg)
            # Re-diagnose so the report and the connection dot reflect the new state.
            after = smb_doctor.diagnose(host)
            s = smb_doctor.summary(after)
            self._emit("conn", ok=s["transfer_ok"])
            self._emit("fixstate", has=bool(s["fixable"]), findings=after)
            if not s["fixable"]:
                self._log_t("gui.log.fix.resolved")

        self._run_async(job, self.player_log)

    def on_wake(self) -> None:
        ip = self.host_var.get().strip()
        mac = self.mac_var.get().strip()
        if not ip and not mac:
            self._warn("gui.warn.enter_ip")
            return

        def send_packet() -> None:
            hap_common.send_wol(mac)
            self._log_t("gui.log.wol_sent", mac=mac)

        def job() -> None:
            if not ip:
                send_packet()
                return
            player = hap_client.HAP(ip, timeout=5)
            self._status_t("web.power.waking")
            try:
                player.wake()
            except hap_client.HAPError as exc:
                # Network standby may leave only the Ethernet adapter listening.
                self._log_t("web.err.action", msg=str(exc))
                if mac:
                    send_packet()

            # A successful write is not a power reading. Allow for startup timeouts.
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not self.stop_event.is_set():
                try:
                    active = player.power_status() == "active"
                except hap_client.HAPError:
                    active = False
                if active:
                    learned = ""
                    if not mac:
                        with contextlib.suppress(hap_client.HAPError, ValueError):
                            address = player.system_info().mac or ""
                            hap_common.mac_to_bytes(address)
                            learned = address
                    self._emit("wake_result", ip=ip, active=True, mac=learned)
                    return
                self.stop_event.wait(1)
            if not self.stop_event.is_set():
                self._emit("wake_result", ip=ip, active=False, mac="")

        self._run_async(job, self.player_log)

    # ---------- updates ----------

    def _start_update_check(self, interactive: bool) -> None:
        """Ask GitHub on a background thread; the answer arrives through the queue.

        `interactive` is the Help-menu path: it bypasses the day-long cache and
        always answers with a dialog, even "you are up to date".
        """
        self._bg_jobs += 1

        def done(status: hap_update.Status) -> None:
            self._emit("update", status=status, interactive=interactive)

        hap_update.check_in_background(done, force=interactive)
        self._schedule_poll()

    def _refresh_update_button(self) -> None:
        status = self._update_status
        if status is not None and status.available and status.latest is not None:
            self.update_btn.configure(text=self._T("gui.update.btn", version=status.latest.version))
            if not self.update_btn.winfo_manager():
                self.update_btn.pack(side="right", padx=(0, 10))
        elif self.update_btn.winfo_manager():
            self.update_btn.pack_forget()

    def _on_update_status(self, status: hap_update.Status, interactive: bool) -> None:
        self._update_status = status
        self._refresh_update_button()
        if status.available and status.latest is not None:
            if not self.busy:
                self.status_var.set(
                    self._T(
                        "gui.update.available",
                        version=status.latest.version,
                        current=status.current,
                    )
                )
            if interactive:
                self.on_update()
            return
        if not interactive:
            return
        if status.disabled:
            self._info("gui.update.disabled", env=hap_update.OPT_OUT_ENV)
        elif status.error and status.latest is None:
            self._warn("gui.update.check_failed", err=status.error)
        else:
            self._info("gui.update.up_to_date", current=status.current)
            if not self.busy:
                self.status_var.set(self._T("gui.status.ready"))

    def on_check_updates(self) -> None:
        if not self.busy:
            self.status_var.set(self._T("gui.update.checking"))
        self._start_update_check(interactive=True)

    # ---------- the phone remote ----------

    def _remote_urls(self, port: int) -> tuple[str, str]:
        """(this computer's address for the remote, the phone's)."""
        lan = discover.primary_lan_ip() or "127.0.0.1"
        return f"http://127.0.0.1:{port}/", f"http://{lan}:{port}/"

    def on_remote(self) -> None:
        """Start the web remote for the player, or stop it."""
        if self._remote is not None:
            self._stop_remote()
            return
        if not self._need_host():
            return
        import webui

        try:
            server, thread = webui.start_server(
                self.host_var.get().strip(), config_path=CONFIG_PATH
            )
        except OSError as e:
            messagebox.showerror(self._T("gui.app_title"), self._T("gui.remote.failed", err=e))
            return
        server.desktop_lang = self.lang
        self._remote = (server, thread)
        here, phone = self._remote_urls(server.server_address[1])
        self.remote_var.set(self._T("gui.remote.running", here=here, phone=phone))
        self.remote_btn.configure(text=self._T("gui.remote.stop"))
        self.remote_open_btn.configure(state="normal")

    def on_covers_visual(self) -> None:
        """The cover editor, in the browser: the albums and their covers as pictures.

        Tk cannot show a JPEG without an image library; a browser shows them all. The
        editor runs inside the web remote (started here if it is not running yet) and
        takes over the check this tab already made, if any.
        """
        if self._remote is None:
            self._persist()
            self.on_remote()
            if self._remote is None:
                return
        import webui

        if webui.HAPHandler.desk is not None and self._cover_report is not None:
            webui.HAPHandler.desk.adopt(self._cover_report)
        here = self._remote_urls(self._remote[0].server_address[1])[0]
        webbrowser.open(here.rstrip("/") + "/#/covers")

    def on_remote_open(self) -> None:
        if self._remote is not None:
            webbrowser.open(self._remote_urls(self._remote[0].server_address[1])[0])

    def _stop_remote(self) -> None:
        if self._remote is None:
            return
        server, _thread = self._remote
        self._remote = None
        with contextlib.suppress(Exception):
            server.shutdown()
            server.server_close()
        self.remote_var.set("")
        with contextlib.suppress(tk.TclError):
            self.remote_btn.configure(text=self._T("gui.remote.start"))
            self.remote_open_btn.configure(state="disabled")

    def on_selftest_hint(self) -> None:
        self._info("gui.selftest.hint", path=CONFIG_PATH.parent)

    def on_about(self) -> None:
        self._info("gui.about.text", version=hap_update.VERSION, url=GITHUB_URL)

    def on_update(self) -> None:
        """One click: download (or pull) the new version, then restart into it."""
        status = self._update_status
        if self.busy or status is None or not status.available or status.latest is None:
            return
        version = status.latest.version
        kind = hap_update.install_kind()
        if kind == "frozen" and not SELF_REPLACING_EXE:
            # A signed .app cannot replace itself: the release page has the new one.
            webbrowser.open(status.latest.url or RELEASES_URL)
            return
        confirm = "gui.update.confirm_exe" if kind == "frozen" else "gui.update.confirm_source"
        if not messagebox.askyesno(self._T("gui.app_title"), self._T(confirm, version=version)):
            return
        self._persist()
        url = status.latest.url

        def job():
            shown = [-1]

            def progress(done: int, total: int) -> None:
                if not total:
                    return
                pct = done * 100 // total
                if pct == shown[0]:
                    return
                if shown[0] < 0:
                    self._emit("progmax", total=total)
                shown[0] = pct
                self._emit("progress", value=done)
                self._status_t("gui.update.downloading", version=version, pct=pct)

            try:
                result = hap_update.apply(status, progress=progress, launch=True)
            except hap_update.UpdateError as e:
                self._emit("update_failed", err=str(e), url=url)
                return
            self._emit("log", line=result.message)
            self._emit("updated", result=result, version=version)

        self._run_async(job, self.transfer_log, use_progress=True)

    def _on_updated(self, result: hap_update.Result, version: str) -> None:
        if result.launched:
            self._info("gui.update.launched", version=version)
            self._on_close()
        elif result.restart:
            if messagebox.askyesno(
                self._T("gui.app_title"),
                self._T("gui.update.applied_restart", version=version, msg=result.message),
            ):
                self._persist()
                hap_update.restart_self()
        else:
            self._info("gui.update.up_to_date", current=hap_update.VERSION)

    def on_stop(self) -> None:
        self.stop_event.set()
        self.status_var.set(self._T("gui.status.stop_requested"))

    def _scan_options(self) -> dict:
        """Everything a scan needs, read from the widgets on the main thread.

        The worker must never touch a tk variable: outside the main loop such a
        call blocks (or raises "main thread is not in main loop").
        """
        return {
            "cfg": self._cfg(),
            "maps": self._collect_maps(),
            "include_unsupported": self.unsupported_var.get(),
            "refresh": self.refresh_var.get(),
            "new_only": self.new_only_var.get(),
        }

    def _scan_maps(self, lazy: core.LazySmb, opts: dict) -> tuple[list[dict], int]:
        """Analyse every mapped folder; returns (scans, number of maps whose folder is gone).

        Runs on the worker thread with the options captured by `_scan_options`.
        """
        cfg, maps = opts["cfg"], opts["maps"]
        include_unsup, refresh, new_only = (
            opts["include_unsupported"],
            opts["refresh"],
            opts["new_only"],
        )
        scans: list[dict] = []
        missing = 0
        # The HAP lines first: keeping the player up to date is the point; copies follow.
        for m in sorted(maps, key=core.is_local_map):
            target = core.map_target(m)
            self._log_t("gui.log.analyzing", local=m["local"], share=target)
            s = core.scan_map(
                cfg,
                lazy,
                m,
                include_unsup,
                refresh,
                new_only=new_only,
                on_scan=self._log_scan,
                on_progress=self._listing_progress(target),
            )
            if s is None:
                problem = core.local_map_problem(m) if core.is_local_map(m) else None
                if problem in ("dest_unreachable", "overlap"):
                    self._log_t(f"gui.log.{problem}", local=m["local"], dest=m["dest"])
                else:
                    self._log_t("gui.log.folder_missing", local=m["local"])
                missing += 1
            else:
                scans.append(s)
        return scans, missing

    def on_plan(self) -> None:
        if not (self._need_host() and self._need_maps() and self._need_pysmb()):
            return
        self._persist()  # using the app remembers the setup — no manual save needed
        opts = self._scan_options()

        def job():
            lazy = core.LazySmb(opts["cfg"]["host"])
            try:
                scans, _missing = self._scan_maps(lazy, opts)
                total, removals = core.plan_totals(scans)
                self._status_t("gui.status.analysis_done", n=total)
                self._emit(
                    "log",
                    line="\n"
                    + self._T("gui.log.plan", n=total)
                    + (self._T("gui.log.plan_new_only") if opts["new_only"] else ""),
                )
                if removals:
                    self._log_t("gui.log.plan_deletions", n=removals)
            finally:
                lazy.close()

        self._run_async(job, self.transfer_log, use_progress=True)

    def on_sync(self) -> None:
        if not (self._need_host() and self._need_maps() and self._need_pysmb()):
            return
        self._persist()  # using the app remembers the setup — no manual save needed
        opts = self._scan_options()
        cfg = opts["cfg"]

        def job():
            lazy = core.LazySmb(cfg["host"])
            try:
                scans, _missing = self._scan_maps(lazy, opts)
                jobs = core.jobs_for(scans)
                local_work = [s for s in scans if core.is_local_scan(s) and core.pending(s)]
                if not jobs and not local_work:
                    self._status_t("gui.status.in_sync")
                    self._emit("log", line="\n" + self._T("gui.log.in_sync"))
                    return
                done, failed = self._sync_hap(lazy, cfg, scans, jobs)
                deleted = 0
                for s in local_work:
                    if self.stop_event.is_set():
                        break
                    self._emit("progmax", total=core.pending(s))
                    self._emit(
                        "log",
                        line="\n"
                        + self._T("gui.log.copying_local", n=core.pending(s), dest=s["dest"]),
                    )
                    d, f, rm = core.sync_local(
                        s, on_event=self._transfer_event, should_cancel=self.stop_event.is_set
                    )
                    done, failed, deleted = done + d, failed + f, deleted + rm
                self._status_t("gui.status.done", done=done, failed=failed)
                self._emit("log", line="\n" + self._T("gui.log.done", done=done, failed=failed))
                if deleted:
                    self._log_t("gui.log.deleted_total", n=deleted)
                if jobs:
                    self._log_t("gui.log.reindex")
            finally:
                lazy.close()

        self._run_async(job, self.transfer_log, use_progress=True)

    def _sync_hap(
        self, lazy: core.LazySmb, cfg: dict, scans: list[dict], jobs: list
    ) -> tuple[int, int]:
        """Upload the HAP part of a sync (worker thread). Returns (done, failed).

        A share the HAP does not serve right now (a USB disk it has not mounted) is
        reported once and its files skipped, instead of failing one by one.
        """
        if not jobs:
            return 0, 0
        smb = lazy.smb
        smb.reconnect()  # a long listing can desync SMB1 — upload on a fresh connection
        failed = 0
        for share in core.unreachable_shares(smb, sorted({j.share for j in jobs})):
            skipped = [j for j in jobs if j.share == share]
            jobs = [j for j in jobs if j.share != share]
            failed += len(skipped)
            self._emit(
                "log", line="\n" + self._T("gui.log.share_unreachable", share=share, n=len(skipped))
            )
        if not jobs:
            return 0, failed
        self._emit("progmax", total=len(jobs))
        self._emit("log", line="\n" + self._T("gui.log.transferring", n=len(jobs)))
        index_by_share = {s["share"]: s["remote"] for s in scans if not core.is_local_scan(s)}
        done, f = core.transfer(
            smb,
            jobs,
            index_by_share,
            on_event=self._transfer_event,
            should_cancel=self.stop_event.is_set,
        )
        for share, idx in index_by_share.items():
            core.save_cache(cfg, share, idx)
        return done, failed + f

    def _transfer_event(self, kind: str, **e) -> None:
        """Progress callback for `core.transfer` (runs on the worker thread)."""
        if kind == "file_done":
            self._emit("progress", value=e["i"])
            self._emit("status", text=f"{e['i']}/{e['total']} — {e['share']}:/{e['rel']}")
            self._emit(
                "log",
                line=f"  [{e['i']}/{e['total']}] {e['share']}:/{e['rel']}  "
                f"({human_size(e['size'])})",
            )
        elif kind == "file_failed":
            self._emit("progress", value=e["i"])
            self._log_t(
                "gui.log.file_failed",
                i=e["i"],
                total=e["total"],
                share=e["share"],
                rel=e["rel"],
                error=e["error"],
            )
        elif kind == "file_deleted":
            self._emit("progress", value=e["i"])
            self._log_t(
                "gui.log.file_deleted", i=e["i"], total=e["total"], share=e["share"], rel=e["rel"]
            )
        elif kind == "file_kept":
            self._emit("progress", value=e["i"])
            self._log_t(
                "gui.log.file_kept", i=e["i"], total=e["total"], share=e["share"], rel=e["rel"]
            )
        elif kind == "delete_failed":
            self._emit("progress", value=e["i"])
            self._log_t(
                "gui.log.delete_failed",
                i=e["i"],
                total=e["total"],
                share=e["share"],
                rel=e["rel"],
                error=e["error"],
            )
        elif kind == "cancelled":
            self._emit("log", line="\n" + self._T("gui.log.cancelled", i=e["i"], total=e["total"]))

    # ---------- covers ----------

    def on_covers_check(self, quiet: bool = False) -> None:
        """Count the albums with a cover, look the others up, and list them to tick.

        The player's own catalogue settles the albums it already shows with a cover
        (seconds, not hours); only the others are read. `quiet`: the automatic
        refresh when the tab opens, which asks nothing and warns about nothing."""
        if quiet:
            if self.busy or not self.host_var.get().strip() or not self._collect_maps():
                return
            try:
                import smb  # noqa: F401
            except ImportError:
                return
        elif not (self._need_host() and self._need_maps() and self._need_pysmb()):
            return
        self._persist()
        opts = self._scan_options()

        def job():
            lazy = core.LazySmb(opts["cfg"]["host"])
            try:
                player_art = core.player_cover_index(opts["cfg"], on_event=self._cover_audit_event)
                report = core.audit_covers(
                    opts["cfg"],
                    lazy,
                    opts["maps"],
                    opts["refresh"],
                    on_event=self._cover_audit_event,
                    should_cancel=self.stop_event.is_set,
                    player_art=player_art,
                )
            except Exception as e:
                if not quiet:
                    raise  # a dialog, as for any job the owner started
                # Nobody asked: a line in the log, no dialog over whatever they are doing.
                self._log_t("gui.log.covers_quiet_failed", error=str(e))
                self._status_t("gui.status.ready")
                return
            finally:
                lazy.close()
            self._emit("covers_report", report=report)
            self._status_t("gui.status.ready")

        self._run_async(job, self.covers_log)

    def _show_last_cover_check(self) -> None:
        """The last finished check, at once, before the quiet refresh replaces it."""
        data = core.load_cover_summary(self._cfg())
        if not data or self._cover_report is not None:
            return
        rows = [r for r in data["missing"] if isinstance(r, dict)]
        self.covers_summary.configure(
            text=self._T(
                "gui.covers.last_check",
                when=str(data.get("when", "")),
                have=int(data.get("have") or 0),
                missing=len(rows),
            )
        )
        tree = self.covers_tree
        tree.delete(*tree.get_children())
        for r in rows:
            a = hap_covers.AuditAlbum(
                "",
                str(r.get("rel", "")),
                artist=str(r.get("artist", "")),
                album=str(r.get("album", "")),
                status=str(r.get("status", "")),
                detail=str(r.get("detail", "")),
            )
            result = self._cover_result(a) if a.status else ""
            found = str(r.get("found", ""))
            if found and a.status in ("found", "uncertain"):
                result = self._T(f"gui.covers.r.{a.status}", found=found, detail=a.detail)
            tree.insert("", "end", values=("", a.rel, a.artist, a.album, result))

    def _on_covers_shown(self) -> None:
        """First visit of the Covers tab: the last check now, a quiet refresh behind it."""
        if self._covers_refreshed:
            return
        self._covers_refreshed = True
        self._show_last_cover_check()
        self.on_covers_check(quiet=True)

    def _cover_audit_event(self, kind: str, **d) -> None:
        """Audit progress (worker thread): the status line; the lost connection once."""
        if kind == "covers_catalogue":
            self._status_t("gui.status.covers_catalogue")
        elif kind == "covers_catalogue_failed":
            self._log_t("gui.log.covers_catalogue_failed", error=d.get("error", ""))
        elif kind == "cover_check":
            self._status_t("gui.status.covers_checking", i=d["i"], total=d["total"])
        elif kind == "cover_lookup":
            self._status_t("gui.status.covers_looking", i=d["i"], total=d["total"], rel=d["rel"])
        elif kind == "covers_offline":
            self._log_t("gui.log.covers_offline")

    def _cover_result(self, a) -> str:
        """The 'Cover found' column, in the current language."""
        if a.status == "not_found" and a.detail == "no_art":
            return self._T("gui.covers.r.no_art")
        return self._T(f"gui.covers.r.{a.status}", found=a.found, ext=a.detail, detail=a.detail)

    def _show_cover_report(self, report) -> None:
        """Fill the checklist (main thread). Found albums are ticked, uncertain ones not."""
        self._cover_report = report
        tree = self.covers_tree
        tree.delete(*tree.get_children())
        self._cover_rows.clear()
        self._cover_ticks.clear()
        n = hap_covers.counts(report.albums, report.missing)
        key = "gui.covers.summary" if n["missing"] else "gui.covers.summary_all"
        self.covers_summary.configure(text=self._T(key, have=n["have"], missing=n["missing"]))
        for a in report.missing:
            artist, album = a.artist, a.album
            iid = tree.insert("", "end", values=("", a.rel, artist, album, self._cover_result(a)))
            self._cover_rows[iid] = a
            self._cover_ticks[iid] = a.ticked_by_default
            self._draw_tick(iid)

    def _draw_tick(self, iid: str) -> None:
        a = self._cover_rows[iid]
        mark = ("☑" if self._cover_ticks[iid] else "☐") if a.applicable else "–"
        self.covers_tree.set(iid, "tick", mark)

    def _toggle_cover(self, iid: str) -> None:
        if iid in self._cover_rows and self._cover_rows[iid].applicable:
            self._cover_ticks[iid] = not self._cover_ticks[iid]
            self._draw_tick(iid)

    def _on_cover_click(self, event) -> None:
        tree = self.covers_tree
        if (
            tree.identify_region(event.x, event.y) == "cell"
            and tree.identify_column(event.x) == "#1"
        ):
            self._toggle_cover(tree.identify_row(event.y))

    def _sort_covers(self, col: str) -> None:
        """Sort the checklist by a column; a second click on it reverses the order."""
        last, reverse = self._cover_sort
        reverse = not reverse if last == col else False
        self._cover_sort = (col, reverse)
        tree = self.covers_tree

        def key(iid: str):
            if col == "tick":
                return (not self._cover_ticks.get(iid, False), tree.set(iid, "folder").lower())
            return (tree.set(iid, col).lower(),)

        for i, iid in enumerate(sorted(tree.get_children(), key=key, reverse=reverse)):
            tree.move(iid, "", i)

    def on_covers_apply(self) -> None:
        report = self._cover_report
        if report is None:
            self._warn("gui.covers.check_first")
            return
        chosen = [self._cover_rows[i] for i, on in self._cover_ticks.items() if on]
        if not chosen:
            self._warn("gui.covers.nothing_ticked")
            return
        # The answer may have been given in the web page since: the file decides.
        where = core.covers_choice(CONFIG_PATH)
        if not where:
            where = self._ask_cover_where()
            if not where:
                return
            core.remember_covers_choice(CONFIG_PATH, where)
        self.covers_where_var.set(where)
        if where != "files" and not self._need_pysmb():
            return
        label = self._T(f"gui.covers.to_{where}")
        if not messagebox.askyesno(
            self._T("gui.app_title"), self._T("gui.covers.confirm", n=len(chosen), where=label)
        ):
            return
        self._persist()
        cfg = self._cfg()
        lang = self.lang

        def job():
            lazy = core.LazySmb(cfg["host"])
            try:
                r = core.apply_covers(
                    cfg,
                    lazy,
                    report,
                    chosen,
                    where,
                    on_event=self._cover_apply_event,
                    should_cancel=self.stop_event.is_set,
                )
            finally:
                lazy.close()
            for line in hap_coverdesk.change_lines(cfg, r, lang, where):
                self._emit("log", line=line)
            self._status_t("gui.status.ready")

        self._run_async(job, self.covers_log)

    def _remember_cover_where(self) -> None:
        """A choice made in the tab is the owner's answer: kept at once."""
        where = self.covers_where_var.get()
        if where in core.COVER_TARGETS:
            with contextlib.suppress(OSError):
                core.remember_covers_choice(CONFIG_PATH, where)

    def _ask_cover_where(self) -> str:
        """Asked once, before the first Apply: where should the covers go? "" if cancelled."""
        win = tk.Toplevel(self.root)
        win.title(self._T("gui.covers.where"))
        win.transient(self.root)
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame, text=self._T("gui.covers.ask.title"), font=("TkDefaultFont", 12, "bold")
        ).pack(anchor="w")
        ttk.Label(frame, text=self._T("gui.covers.ask.intro"), wraplength=520, justify="left").pack(
            anchor="w", pady=(4, 10)
        )
        choice = tk.StringVar(value="")
        buttons: list[ttk.Button] = []
        for target in ("files", "player", "both"):
            box = ttk.Frame(frame, padding=(0, 6))
            box.pack(fill="x")
            title = self._T(f"gui.covers.to_{target}")
            if target == "files":
                title += "  —  " + self._T("gui.covers.ask.advised")
            ttk.Radiobutton(
                box,
                text=title,
                variable=choice,
                value=target,
                command=lambda: [b.configure(state="normal") for b in buttons],
            ).pack(anchor="w")
            ttk.Label(
                box,
                text=self._T(f"gui.covers.ask.{target}"),
                foreground="#777",
                wraplength=500,
                justify="left",
            ).pack(anchor="w", padx=(24, 0))
        ttk.Label(frame, text=self._T("gui.covers.ask.later"), foreground="#777").pack(
            anchor="w", pady=(8, 0)
        )
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(14, 0))
        answer = [""]

        def done(ok: bool) -> None:
            answer[0] = choice.get() if ok else ""
            win.destroy()

        ok_btn = ttk.Button(row, text=self._T("gui.covers.ask.ok"), command=lambda: done(True))
        ok_btn.configure(state="disabled")  # nothing is chosen for the owner
        buttons.append(ok_btn)
        ok_btn.pack(side="right")
        ttk.Button(row, text=self._T("gui.btn.cancel"), command=lambda: done(False)).pack(
            side="right", padx=6
        )
        win.protocol("WM_DELETE_WINDOW", lambda: done(False))
        win.grab_set()
        self.root.wait_window(win)
        return answer[0]

    def _cover_apply_event(self, kind: str, **d) -> None:
        """Apply progress (worker thread)."""
        if kind == "cover_album":
            a = d["album"]
            line = self._T("gui.covers.album_line", i=d["i"], total=d["total"], rel=a.rel)
            self._emit("status", text=line)
            self._emit("log", line=line + f"  ({a.found})")
        elif kind == "cover_file_failed":
            self._log_t("gui.log.cover_file_failed", rel=d["rel"], error=d["error"])
        elif kind == "cover_not_local":
            self._log_t("gui.log.cover_not_local")
        elif kind == "cover_album_failed":
            self._log_t("gui.log.cover_album_failed", error=d["error"])
        elif kind == "cancelled":
            self._log_t("gui.log.cancelled", i=d["i"], total=d["total"])

    def on_validate(self) -> None:
        folder = self.validate_dir.get().strip()
        if not folder or not os.path.isdir(folder):
            self._warn("gui.warn.valid_folder")
            return

        def job():
            self._emit("log", line=self._T("gui.log.scanning_folder", folder=folder) + "\n")
            r = comp.scan_folder(folder)
            for key, value in (
                ("gui.val.playable", r["n_ok"]),
                ("gui.val.unsupported", r["n_unsup"]),
                ("gui.val.junk", r["n_junk"]),
                ("gui.val.over_ceiling", r["n_hi"]),
                ("gui.val.missing_cover", len(r["no_cover"])),
            ):
                self._emit("log", line=f"{self._T(key):<32}: {value}")
            self._log_section(self._T("gui.val.sec.junk"), r["junk"])
            self._log_section(self._T("gui.val.sec.unsupported"), r["unsup"])
            self._log_section(self._T("gui.val.sec.hires"), r["hires"])
            self._log_section(self._T("gui.val.sec.no_cover"), r["no_cover"])
            clean = r["n_unsup"] == r["n_junk"] == r["n_hi"] == 0
            self._emit("log", line="\n" + self._T("gui.val.ok" if clean else "gui.val.issues"))

        self._run_async(job, self.validate_log)

    def on_diff(self) -> None:
        db, folder = self.diff_db.get().strip(), self.diff_dir.get().strip()
        if not db or not os.path.isfile(db):
            self._warn("gui.warn.choose_db")
            return
        if not folder or not os.path.isdir(folder):
            self._warn("gui.warn.choose_local")
            return

        def job():
            self._emit("log", line=self._T("gui.log.comparing") + "\n")
            r = comp.diff_library(db, folder)
            self._log_t("gui.diff.have", n=r["have_count"])
            self._emit("log", line=self._T("gui.diff.local", path=os.path.abspath(folder)) + "\n")
            self._log_section(
                self._T("gui.diff.new", n=len(r["new"])), r["new"], "+", limit=len(r["new"])
            )
            self._log_section(
                self._T("gui.diff.existing", n=len(r["existing"])), r["existing"], "="
            )

        self._run_async(job, self.diff_log)

    # ---------- log formatting (worker thread) ----------

    LOG_CAP = 300  # keep the on-screen log snappy; the FULL list always goes to the plan file

    def _listing_progress(self, share: str):
        """Callback for the slow remote SMB listing — shows a live file count in the status
        line so the user sees the scan is alive (the bar keeps pulsing meanwhile)."""
        return lambda n: self._status_t("gui.status.listing", share=share, n=f"{n:,}")

    def _source_label(self, source: str) -> str:
        """hap_sync's English source label ("cache ...", "live scan, ...") translated."""
        if source.startswith("cache "):
            return self._T("gui.source.cache", when=source.removeprefix("cache "))
        live = re.fullmatch(r"live scan, (\d+) files(?:, (\d+) dirs unreadable)?", source)
        if not live:
            return source
        label = self._T("gui.source.live", n=live[1])
        if live[2]:
            label += " · " + self._T("gui.source.unreadable", n=live[2])
        return label

    def _log_scan(self, s: dict) -> None:
        todo, remote = s["todo"], s["remote"]
        new_only = s.get("new_only")
        to_go = core.actionable(s)
        local = core.is_local_scan(s)
        size = human_size(sum(t.size for t in to_go))
        junk = s["skipped"]["junk"]
        if local:
            summary = self._T(
                "gui.log.local_summary", remote=len(remote), n=len(to_go), size=size, junk=junk
            )
        else:
            summary = self._T(
                "gui.log.scan_summary",
                source=self._source_label(s["source"]),
                remote=len(remote),
                n=len(to_go),
                size=size,
                junk=junk,
                unsupported=s["skipped"]["unsupported"],
            )
        self._emit("log", line="  " + summary)

        changed, new = core.split_plan(todo)
        cap = self.LOG_CAP
        where = "copy" if local else "HAP"
        # CHANGED first — these are the surprising ones (path already on the HAP, bytes differ).
        if changed:
            if local:
                head = "\n  " + self._T("gui.log.local_changed_head", n=len(changed))
            else:
                head = (
                    "\n  "
                    + self._T("gui.log.changed_head", n=len(changed))
                    + self._T("gui.log.changed_skipped" if new_only else "gui.log.changed_hint")
                    + self._T("gui.log.changed_tail")
                )
            self._emit("log", line=head)
            for entry in changed[:cap]:
                self._emit(
                    "log",
                    line=f"      ~ {entry.rel}  ({core.describe_changed(entry, remote, where)})",
                )
            if len(changed) > cap:
                self._emit(
                    "log", line="      " + self._T("gui.log.more_in_file", n=len(changed) - cap)
                )
        if new:
            head = "gui.log.local_new_head" if local else "gui.log.new_head"
            self._emit("log", line="\n  " + self._T(head, n=len(new)))
            for entry in new[:cap]:
                self._emit("log", line=f"      + {entry.rel}  ({human_size(entry.size)})")
            if len(new) > cap:
                self._emit("log", line="      " + self._T("gui.log.more_in_file", n=len(new) - cap))
        self._log_orphans(s)

        # Always dump the COMPLETE plan to a file so nothing is ever hidden behind a cap.
        try:
            plan_path = core.write_plan_file(s, CONFIG_PATH.parent)
            self._emit(
                "log", line="\n  " + self._T("gui.log.plan_saved", n=len(todo), path=plan_path)
            )
        except OSError as e:
            self._emit("log", line="  " + self._T("gui.log.plan_save_failed", err=e))

    def _log_orphans(self, s: dict) -> None:
        """The files in a local copy that are no longer in its source, and their fate."""
        orphans = s.get("orphans") or []
        if not orphans:
            return
        if s.get("delete") == "list":
            head = self._T("gui.log.orphans_list", n=len(orphans))
        elif s.get("unreadable"):
            head = self._T(
                "gui.log.orphans_unreadable",
                n=len(orphans),
                bad=len(s["unreadable"]),
                first=s["unreadable"][0],
            )
        elif s.get("held"):
            head = self._T("gui.log.orphans_held", n=len(orphans), total=len(s["remote"]))
        else:
            head = self._T("gui.log.orphans_mirror", n=len(orphans))
        self._emit("log", line="\n  " + head)
        cap = self.LOG_CAP
        for d in orphans[:cap]:
            self._emit("log", line=f"      - {d.rel}  ({human_size(d.size)})")
        if len(orphans) > cap:
            self._emit("log", line="      " + self._T("gui.log.more_in_file", n=len(orphans) - cap))

    def _log_section(self, title: str, items: list, marker: str = "-", limit: int = 25) -> None:
        if not items:
            return
        self._emit("log", line=f"\n{title}:")
        for it in items[:limit]:
            self._emit("log", line=f"  {marker} {it}")
        if len(items) > limit:
            self._emit("log", line="  " + self._T("gui.log.more", n=len(items) - limit))

    def run(self) -> None:
        if sys.platform == "darwin":
            self.root.withdraw()
            self._choose_initial_language()
            self.root.deiconify()
        self.root.mainloop()


def main(argv: list[str] | None = None) -> int:
    """HAP Sync's old entry point: HAP Manager, opened on the Music tab."""
    import hap_manager

    args = list(sys.argv[1:] if argv is None else argv)
    return hap_manager.main(["--tab", "music", *args])


if __name__ == "__main__":
    raise SystemExit(main())
