"""Reads Linux programs through AT-SPI, the interface screen readers use, in the shape the server expects.

El looks like the UI Automation wrapper used on Windows: element_info, descendants(), window_text(), rectangle().
Control types carry the Windows names (Button, Edit, ListItem ...), so rules, lists and saved text stay the same.
Every walk is bounded in elements and in time: a spreadsheet reports two billion cells.
"""
from __future__ import annotations

import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

import x11  # noqa: E402

Atspi.set_timeout(3000, 6000)
MAX_NODES = 3000
WALK_S = 8.0
BIG = 250            # more children than this: read only what is on screen
R, S = Atspi.Role, Atspi.StateType


def _roles(*names: str) -> list:
    return [getattr(R, n) for n in names if hasattr(R, n)]


TYPES = {}
for _type, _names in {
    "Button": ("PUSH_BUTTON", "BUTTON", "TOGGLE_BUTTON", "PUSH_BUTTON_MENU"),
    "MenuItem": ("MENU_ITEM", "MENU", "CHECK_MENU_ITEM", "RADIO_MENU_ITEM", "TEAROFF_MENU_ITEM"),
    "ListItem": ("LIST_ITEM",), "TabItem": ("PAGE_TAB",), "Hyperlink": ("LINK",), "CheckBox": ("CHECK_BOX", "SWITCH"),
    "RadioButton": ("RADIO_BUTTON",), "ComboBox": ("COMBO_BOX",), "TreeItem": ("TREE_ITEM",),
    "Edit": ("ENTRY", "PASSWORD_TEXT", "SPIN_BUTTON", "EDITBAR", "AUTOCOMPLETE"),
    "Document": ("DOCUMENT_WEB", "DOCUMENT_FRAME", "DOCUMENT_TEXT", "DOCUMENT_SPREADSHEET", "DOCUMENT_PRESENTATION"),
    "DataItem": ("TABLE_CELL", "ICON"), "Image": ("IMAGE",),
    "Text": ("LABEL", "STATIC", "HEADING", "PARAGRAPH", "CAPTION", "TABLE_COLUMN_HEADER", "COLUMN_HEADER"),
}.items():
    TYPES.update({role: _type for role in _roles(*_names)})
PLUGS = set(_roles("FILLER", "SCROLL_PANE", "DOCUMENT_WEB"))   # a web page runs in its own process, behind these
POPUPS = set(_roles("MENU", "POPUP_MENU"))
TABLES = set(_roles("TABLE", "TREE_TABLE", "DOCUMENT_SPREADSHEET"))


class Gone(RuntimeError):
    """The program closed this control or does not answer."""


class Rect:
    def __init__(self, x: int, y: int, w: int, h: int) -> None:
        self.left, self.top, self.right, self.bottom = x, y, x + w, y + h

    def width(self) -> int:
        return self.right - self.left

    def height(self) -> int:
        return self.bottom - self.top


def ask(fn, default=None):
    """A question to another program; its answer, or default if it has gone, hangs or cannot say."""
    try:
        got = fn()
    except (GLib.Error, RuntimeError, TypeError, AttributeError):
        return default
    return default if got is None else got


def fresh(acc) -> None:
    """Forget what the library remembers of this control. No event loop runs here, so its cache goes stale. (Turning
    the cache off as a whole makes the library hang on GTK 3 programs, 2026-12-30.)"""
    ask(acc.clear_cache_single if hasattr(acc, "clear_cache_single") else acc.clear_cache)


class El:
    """One control. `at` says how to turn its position into screen pixels: (mode, dx, dy)."""

    def __init__(self, acc, at: tuple) -> None:
        self.acc, self.at = acc, at
        self.sheet_cell = False
        self.lost = False                         # a GTK 4 pop-up whose place on screen is not known
        self.element_info = _View(self)
        fresh(acc)
        self.role = ask(acc.get_role, R.INVALID)
        if len(at) == 4 and self.role in POPUPS:
            self._place_popup()

    def _place_popup(self) -> None:
        """GTK 4 reports a pop-up as if it began at its button. Its own X11 window, found by its size, knows better."""
        r = self.rectangle_
        spots = x11.popups(self.at[3], r.width(), r.height()) if r.width() else []
        if len(spots) == 1:
            mode, dx, dy, pid = self.at
            self.at = (mode, dx + spots[0][0] - r.left, dy + spots[0][1] - r.top, pid)
        else:
            self.lost = True

    def has(self, *states) -> bool:
        fresh(self.acc)
        got = ask(self.acc.get_state_set)
        return got is not None and all(got.contains(s) for s in states)

    @property
    def control_type(self) -> str:
        if self.role in _roles("TEXT", "TERMINAL"):
            return "Document" if self.has(S.MULTI_LINE) else "Edit"
        return TYPES.get(self.role, "")

    @property
    def name(self) -> str:
        """The label a person would use: name, the label next to it, its hint, or its text."""
        n = (ask(self.acc.get_name) or "").strip()
        if self.sheet_cell:                       # "B4: 12.50"; empty cells have no name, so lists stay short
            t = self.text(200).strip()
            return f"{n}: {t}" if t else ""
        if n:
            return n
        kind = self.control_type
        if kind in ("Edit", "ComboBox", "Document"):
            for rel in ask(self.acc.get_relation_set, []) or []:
                if rel.get_relation_type() == Atspi.RelationType.LABELLED_BY and rel.get_n_targets():
                    n = (ask(rel.get_target(0).get_name) or "").strip()
            attrs = ask(self.acc.get_attributes, {}) or {}
            n = n or attrs.get("placeholder-text", "") or (ask(self.acc.get_description) or "").strip()
            return n or ("text area" if kind == "Document" and self.has(S.EDITABLE) else "")
        if kind in ("Text", "DataItem", "ListItem", "Hyperlink"):
            n = self.text(200).replace("\ufffc", " ").strip()
        return n or (ask(self.acc.get_description) or "").strip()

    def text(self, cap: int = 200_000) -> str:
        t = ask(self.acc.get_text_iface)
        if t is None:
            return ""
        size = ask(lambda: Atspi.Text.get_character_count(t), 0)
        return ask(lambda: Atspi.Text.get_text(t, 0, min(size, cap)), "") if size > 0 else ""

    @property
    def rectangle_(self) -> Rect:
        mode, dx, dy = self.at[:3]
        c = ask(self.acc.get_component_iface)
        e = ask(lambda: c.get_extents(mode)) if c is not None else None
        return Rect(e.x + dx, e.y + dy, e.width, e.height) if e is not None and e.width > 0 else Rect(0, 0, 0, 0)

    @property
    def visible(self) -> bool:
        return self.has(S.SHOWING, S.VISIBLE)

    @property
    def automation_id(self) -> str:
        return (ask(self.acc.get_attributes, {}) or {}).get("id", "")

    def rectangle(self) -> Rect:
        return self.rectangle_

    def window_text(self) -> str:
        return self.name

    def parent(self) -> El:
        up = ask(self.acc.get_parent)
        if up is None:
            raise Gone("no parent")
        return El(up, self.at)

    def set_focus(self) -> None:
        c = ask(self.acc.get_component_iface)
        if c is None or not ask(c.grab_focus, False):
            raise Gone("cannot take the focus")

    def children(self, shown_only: bool = True) -> list[El]:
        n = ask(self.acc.get_child_count, 0)
        if n > BIG and shown_only and self.role in TABLES:
            return self._cells()
        out: list[El] = []
        if self.lost and shown_only:
            return out                            # better not listed than clicked in the wrong place
        for i in range(min(n, BIG)):
            c = ask(lambda i=i: self.acc.get_child_at_index(i))
            if c is not None:
                out.append(El(c, self.at))
        return out

    def _cells(self) -> list[El]:
        """The cells on screen: from the one in the top left corner, right and down until they leave the window."""
        table, comp = ask(self.acc.get_table_iface), ask(self.acc.get_component_iface)
        box = self.rectangle_
        if table is None or comp is None or not box.width():
            return []
        mode, dx, dy = self.at[:3]
        first = ask(lambda: comp.get_accessible_at_point(box.left - dx + 4, box.top - dy + 4, mode))
        at = ask(first.get_index_in_parent, 0) if first is not None else 0
        row0, col0 = ask(lambda: table.get_row_at_index(at), 0), ask(lambda: table.get_column_at_index(at), 0)
        out: list[El] = []
        cols = 40
        for r in range(max(row0, 0), max(row0, 0) + 80):
            for k in range(cols):
                acc = ask(lambda r=r, k=k: table.get_accessible_at(r, max(col0, 0) + k))
                el = El(acc, self.at) if acc is not None else None
                if el is None or not el.has(S.SHOWING):
                    if k == 0:
                        return out
                    cols = k
                    break
                el.sheet_cell = True
                out.append(el)
        return out

    def walk(self, shown_only: bool = True):
        """This control's descendants, in reading order."""
        end, count, todo = time.time() + WALK_S, 0, list(reversed(self.children(shown_only)))
        while todo and count < MAX_NODES and time.time() < end:
            el = todo.pop()
            count += 1
            if shown_only and not el.has(S.SHOWING):
                if el.role in PLUGS:                         # WebKit's outer boxes never say that they show
                    todo.extend(reversed(el.children()))
                continue
            yield el
            kids = el.children(shown_only)
            if len(kids) == 1 and el.control_type == "Button" == kids[0].control_type and kids[0].name in ("", el.name):
                kids = kids[0].children(shown_only)      # GTK 4: a menu button holds a second button of the same name
            todo.extend(reversed(kids))

    def descendants(self, control_type: str | None = None):
        return self.walk() if control_type is None else [e for e in self.walk() if e.control_type == control_type]


# the server reads element_info.rectangle as a value and calls rectangle() on the wrapper: give each its own view
class _View:
    def __init__(self, el: El) -> None:
        self._el = el

    def __getattr__(self, name: str):
        return getattr(self._el, "rectangle_" if name == "rectangle" else name)


def desktop():
    d = Atspi.get_desktop(0)
    fresh(d)
    return d


def of_window(h: int) -> El | None:
    """The AT-SPI window behind X11 window h: same process and title, else same process and place."""
    pid, title, box = x11.pid(h), x11.title(h), x11.rect(h)
    d, found = desktop(), []
    for i in range(ask(d.get_child_count, 0)):
        app = ask(lambda i=i: d.get_child_at_index(i))
        if app is None:
            continue
        fresh(app)
        same = ask(app.get_process_id, -1) == pid
        for j in range(min(ask(app.get_child_count, 0), 60)):
            top = ask(lambda app=app, j=j: app.get_child_at_index(j))
            if top is None:
                continue
            named = (ask(top.get_name) or "") == title
            e = ask(lambda top=top: top.get_component_iface().get_extents(Atspi.CoordType.SCREEN))
            size = abs(e.width - (box[2] - box[0])) + abs(e.height - (box[3] - box[1])) if e else 9999
            if (same and (named or size < 80)) or (named and title and size < 80):
                found.append((not same, not named, size, len(found), top, e, app))
    if not found:
        return None
    _s, _n, _z, _k, top, e, app = min(found, key=lambda f: f[:4])
    if (ask(app.get_toolkit_name) or "").upper() == "GTK" and (ask(app.get_toolkit_version) or "").startswith("4"):
        # GTK 4 only knows places inside its window, counted from inside the shadow or border it draws itself
        left, _right, up, _down = x11.shadow(h)
        inner = ask(lambda: top.get_child_at_index(0).get_component_iface().get_extents(Atspi.CoordType.WINDOW))
        if not (left or up) and inner is not None and 0 < box[2] - box[0] - inner.width <= 40:
            left = up = (box[2] - box[0] - inner.width) // 2
        return El(top, (Atspi.CoordType.WINDOW, box[0] + left, box[1] + up, x11.pid(h)))
    if e and abs(e.x - box[0]) <= 80 and abs(e.y - box[1]) <= 80:
        return El(top, (Atspi.CoordType.SCREEN, 0, 0))
    return El(top, (Atspi.CoordType.WINDOW, box[0], box[1]))   # it only knows places inside its window
