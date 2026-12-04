#!/usr/bin/env python3
"""
HAP Manager's tabs, standing up: a dark column on the left, one page at a time.

The column has the web remote's colours (near-black, an orange mark on the page
you are on), a symbol and a word per page, and the pages of a group (the three
Music pages) set in under their heading. It answers the calls HAP Manager made of
`ttk.Notebook`, so the pages are built the same way:

    nav = SideNav(root, title="HAP Manager")
    page = ttk.Frame(nav)
    nav.add(page, text="Player", icon="▶")
    with nav.group(music):            # pages added here sit under "Music"
        nav.add(transfer, text="Transfer")
    nav.select(page)                  # show it
    nav.select()                      # the top-level page shown, as a widget name
    nav.tab(page, text="Lecteur")     # retranslate

Stdlib only (tkinter).
"""

from __future__ import annotations

import contextlib
import sys
import tkinter as tk
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

#: The web remote's palette (tools/web/index.html: --bg, --fg, --muted, --orange).
BAR_BG = "#121217"
BAR_HOVER = "#1d1d25"
BAR_SELECTED = "#26262f"
BAR_FG = "#f4f4f6"
BAR_MUTED = "#a3a3ad"
ACCENT = "#ff7a3d"
BAR_WIDTH = 230

_FAMILY = "Segoe UI" if sys.platform.startswith("win") else "TkDefaultFont"


@dataclass
class _Entry:
    frame: tk.Widget
    row: tk.Frame
    mark: tk.Frame
    icon: tk.Label
    label: tk.Label
    parent: tk.Widget | None = None  # the group heading's page, for a sub-page
    children: list[tk.Widget] = field(default_factory=list)


class SideNav(tk.Frame):
    """A vertical tab bar and the page area beside it."""

    def __init__(
        self,
        master: tk.Misc,
        title: str = "",
        on_change: Callable[[tk.Widget], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.on_change = on_change
        self.bar = tk.Frame(self, bg=BAR_BG, width=BAR_WIDTH)
        self.bar.pack(side="left", fill="y")
        self.bar.pack_propagate(False)
        self.body = tk.Frame(self)
        self.body.pack(side="left", fill="both", expand=True, padx=(10, 10), pady=(10, 4))
        self.title = tk.Label(
            self.bar,
            text=title,
            bg=BAR_BG,
            fg=BAR_FG,
            anchor="w",
            font=(_FAMILY, 14, "bold"),
            padx=18,
            pady=18,
        )
        self.title.pack(fill="x")
        self._entries: dict[str, _Entry] = {}
        self._order: list[str] = []
        self._group: tk.Widget | None = None
        self._shown: tk.Widget | None = None

    # ---- building

    @contextlib.contextmanager
    def group(self, heading: tk.Widget) -> Iterator[None]:
        """Pages added inside sit under `heading` (a page already added)."""
        self._group = heading
        try:
            yield
        finally:
            self._group = None

    def add(self, frame: tk.Widget, text: str = "", icon: str = "") -> None:
        parent = self._group
        sub = parent is not None
        row = tk.Frame(self.bar, bg=BAR_BG, cursor="hand2")
        mark = tk.Frame(row, bg=BAR_BG, width=4)
        mark.pack(side="left", fill="y")
        icon_lbl = tk.Label(
            row,
            text=icon,
            bg=BAR_BG,
            fg=BAR_MUTED,
            width=2,
            font=(_FAMILY, 13 if not sub else 10),
        )
        icon_lbl.pack(side="left", padx=(14 if not sub else 30, 6), pady=(9 if not sub else 5))
        label = tk.Label(
            row,
            text=text,
            bg=BAR_BG,
            fg=BAR_FG if not sub else BAR_MUTED,
            anchor="w",
            font=(_FAMILY, 11 if not sub else 10),
        )
        label.pack(side="left", fill="x", expand=True)
        if parent is not None:
            # After the heading's last sub-page (or the heading itself).
            siblings = self._entries[str(parent)].children
            after = self._entries[str(siblings[-1] if siblings else parent)].row
            row.pack(fill="x", after=after)
            siblings.append(frame)
        else:
            row.pack(fill="x")
        entry = _Entry(frame, row, mark, icon_lbl, label, parent)
        self._entries[str(frame)] = entry
        self._order.append(str(frame))
        for w in (row, mark, icon_lbl, label):
            w.bind("<Button-1>", lambda _e, f=frame: self.select(f))
            w.bind("<Enter>", lambda _e, f=frame: self._hover(f, True))
            w.bind("<Leave>", lambda _e, f=frame: self._hover(f, False))
        if self._shown is None and not sub:
            self.select(frame)

    def tab(self, frame: tk.Widget, text: str | None = None) -> None:
        """Rename a page's entry (the only option HAP Manager sets after `add`)."""
        if text is not None:
            self._entries[str(frame)].label.configure(text=text)

    # ---- showing

    def select(self, frame: tk.Widget | None = None) -> str:
        """Show `frame` (a heading shows its first sub-page); return the top-level
        page shown, like ttk.Notebook.select() with no argument."""
        if frame is None:
            return self._top_name()
        entry = self._entries[str(frame)]
        if entry.children:
            frame = entry.children[0]
        if self._shown is not None and str(self._shown) != str(frame):
            self._shown.pack_forget()
        self._shown = frame
        frame.pack(in_=self.body, fill="both", expand=True)
        self._paint()
        if self.on_change is not None:
            self.on_change(frame)
        return self._top_name()

    def current(self) -> tk.Widget | None:
        """The page on screen (a sub-page, not its heading)."""
        return self._shown

    def _top_name(self) -> str:
        if self._shown is None:
            return ""
        entry = self._entries[str(self._shown)]
        return str(entry.parent if entry.parent is not None else self._shown)

    def _active(self, name: str) -> bool:
        """Is this entry the page shown, or the heading of the page shown?"""
        return name == str(self._shown) or name == self._top_name()

    def _paint(self) -> None:
        for name, e in self._entries.items():
            on = self._active(name)
            exact = name == str(self._shown)
            bg = BAR_SELECTED if exact else BAR_BG
            for w in (e.row, e.icon, e.label):
                w.configure(bg=bg)
            e.mark.configure(bg=ACCENT if exact else BAR_BG)
            e.icon.configure(fg=ACCENT if on else BAR_MUTED)
            sub = e.parent is not None
            e.label.configure(fg=BAR_FG if (on or not sub) else BAR_MUTED)

    def _hover(self, frame: tk.Widget, inside: bool) -> None:
        e = self._entries[str(frame)]
        if str(frame) == str(self._shown):
            return
        bg = BAR_HOVER if inside else BAR_BG
        for w in (e.row, e.icon, e.label):
            w.configure(bg=bg)
