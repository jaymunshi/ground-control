"""Ground Control control panel: every setting in one window, saved to the settings file the server reads live.

Run: <venv python> server/panel.py   (setup.ps1 opens it at the end; the /ground-control:panel command too)
Nothing here moves the mouse or acts on other windows. Tests reach out only to the two URLs shown in the panel.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

import requests

import gcconfig
import guard
import voice

TAKEOVER = {"off": "Off: your mouse only delays real input", "work": "Pause when you use the work screen",
            "on": "Pause when you move the mouse anywhere"}
CONFIRM = {"off": "Only for resume (default)", "all": "A real click before every action"}
BRAIN = {"claude": "Claude (your Claude Code login)", "glimmer": "Glimmer on a GPU box (your network)",
         "qwen": "Qwen on this laptop (llama.cpp, port 8091)"}
HTTP_TIMEOUT_S = 4


def _probe(url: str) -> str:
    """'reachable' when the server answers anything over HTTP within the timeout, else the reason."""
    base = url.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return "not an http(s) URL"
    try:
        r = requests.get(base + "/health", timeout=HTTP_TIMEOUT_S)
        return f"reachable (HTTP {r.status_code})"
    except requests.RequestException as exc:
        return f"not reachable: {type(exc).__name__}"


def _monitor_choices() -> list[str]:
    try:
        count = len(guard.monitors())
    except Exception:  # noqa: BLE001  no display: offer the names only
        count = 0
    return ["", "left", "right", "primary"] + [str(i) for i in range(1, count + 1)]


class Panel:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.vars: dict[str, tk.Variable] = {}
        root.title("Ground Control: control panel")
        root.resizable(False, False)
        body = ttk.Frame(root, padding=14)
        body.grid(sticky="nsew")
        row = 0
        for title, builder in (("Work screen", self._screen), ("Safety", self._safety), ("Pace", self._pace),
                               ("Models", self._models), ("Voice", self._voice)):
            box = ttk.LabelFrame(body, text=title, padding=10)
            box.grid(row=row, column=0, sticky="ew", pady=(0, 10))
            box.columnconfigure(1, weight=1)
            builder(box)
            row += 1
        self.env_note = ttk.Label(body, foreground="#9a5b00", wraplength=520, justify="left")
        self.env_note.grid(row=row, column=0, sticky="w")
        row += 1
        bar = ttk.Frame(body)
        bar.grid(row=row, column=0, sticky="ew", pady=(8, 0))
        self.status = ttk.Label(bar, text="", foreground="#555")
        self.status.pack(side="left")
        ttk.Button(bar, text="Close", command=root.destroy).pack(side="right")
        ttk.Button(bar, text="Save", command=self.save).pack(side="right", padx=6)
        self._show_env()

    # ---- helpers -------------------------------------------------------------------------------------------
    def _var(self, name: str, kind=tk.StringVar) -> tk.Variable:
        v = kind(value=gcconfig.get(name) if kind is tk.StringVar else gcconfig.get(name) == "1")
        self.vars[name] = v
        return v

    def _choice(self, box, r: int, label: str, name: str, options: dict) -> None:
        ttk.Label(box, text=label).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=2)
        var = self._var(name)
        shown = tk.StringVar(value=options.get(var.get(), next(iter(options.values()))))
        combo = ttk.Combobox(box, textvariable=shown, values=list(options.values()), state="readonly", width=44)
        combo.grid(row=r, column=1, sticky="w", pady=2)
        reverse = {v: k for k, v in options.items()}
        combo.bind("<<ComboboxSelected>>", lambda _e: var.set(reverse[shown.get()]))

    def _entry(self, box, r: int, label: str, name: str, width: int = 12, hint: str = "") -> None:
        ttk.Label(box, text=label).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=2)
        ttk.Entry(box, textvariable=self._var(name), width=width).grid(row=r, column=1, sticky="w", pady=2)
        if hint:
            ttk.Label(box, text=hint, foreground="#777").grid(row=r, column=2, sticky="w", padx=6)

    def _check(self, box, r: int, label: str, name: str) -> None:
        ttk.Checkbutton(box, text=label, variable=self._var(name, tk.BooleanVar)).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=1)

    # ---- sections ------------------------------------------------------------------------------------------
    def _screen(self, box) -> None:
        ttk.Label(box, text="The agent sees and acts on this screen only").grid(row=0, column=0, sticky="w",
                                                                               padx=(0, 10))
        ttk.Combobox(box, textvariable=self._var("monitor"), values=_monitor_choices(), width=10).grid(
            row=0, column=1, sticky="w")
        ttk.Button(box, text="Show numbers", command=self.show_numbers).grid(row=0, column=2, padx=6)
        ttk.Label(box, text="Blank is allowed only with one screen. Numbers count from the left.",
                  foreground="#777").grid(row=1, column=0, columnspan=3, sticky="w")

    def _safety(self, box) -> None:
        self._choice(box, 0, "Takeover", "takeover", TAKEOVER)
        self._choice(box, 1, "Confirm", "confirm", CONFIRM)
        self._check(box, 2, "Dry run: describe each action, do nothing", "dry_run")
        self._check(box, 3, "Status strip on the work screen", "hud")
        self._check(box, 4, "Show the agent's cursor marker", "ghost")
        ttk.Label(box, text="Always on: refusals for buy/send/delete/close; Ctrl+Alt+Q stops the agent.",
                  foreground="#777").grid(row=5, column=0, columnspan=3, sticky="w")

    def _pace(self, box) -> None:
        self._entry(box, 0, "Wait for you to be idle (s)", "idle_s", hint="before it borrows mouse/keyboard")
        self._entry(box, 1, "Rest before each action (s)", "cooldown", hint="GPU heat; 0 = none")
        self._entry(box, 2, "Typing delay for URLs (s/char)", "url_type_s", hint="demo videos; 0 = fast")

    def _models(self, box) -> None:
        self._check(box, 0, "Rules first: plain steps and exact names skip the models (screen_do)", "rules")
        self._choice(box, 1, "Planner (colleague tasks)", "brain", BRAIN)
        self._url_row(box, 2, "Vision server", "url")
        self._url_row(box, 3, "Glimmer server", "glimmer_url")
        ttk.Label(box, text="Glimmer's key stays in ~/.secrets/glimmer.env; it is never shown or saved here.",
                  foreground="#777").grid(row=4, column=0, columnspan=3, sticky="w")

    def _url_row(self, box, r: int, label: str, name: str) -> None:
        self._entry(box, r, label, name, width=34)
        result = ttk.Label(box, text="", foreground="#555")
        result.grid(row=r, column=3, sticky="w")
        ttk.Button(box, text="Test", command=lambda: result.config(text=_probe(self.vars[name].get()))).grid(
            row=r, column=2, padx=6)

    def _voice(self, box) -> None:
        self._entry(box, 0, "Push-to-talk hotkey", "voice_hotkey", width=18, hint="hold, speak, release")
        ttk.Button(box, text="Start voice", command=self.start_voice).grid(row=0, column=3, padx=6)
        ttk.Label(box, text="Speech is transcribed on this PC (whisper.cpp) and typed where your cursor is; Enter "
                  "is never pressed.\nConfirmations stay a real click, never a spoken yes.",
                  foreground="#777", justify="left").grid(row=1, column=0, columnspan=4, sticky="w")

    # ---- actions -------------------------------------------------------------------------------------------
    def values(self) -> dict:
        out = {}
        for name, var in self.vars.items():
            v = var.get()
            out[name] = ("1" if v else "0") if isinstance(var, tk.BooleanVar) else str(v).strip()
        return out

    def save(self) -> None:
        bad = [n for n in ("idle_s", "cooldown", "url_type_s") if not _is_number(self.values()[n])]
        if bad:
            self.status.config(text=f"Not saved: {', '.join(bad)} must be numbers", foreground="#b00020")
            return
        p = gcconfig.save({**gcconfig.load(), **self.values()})   # keep settings the panel does not show
        self.status.config(text=f"Saved to {p}. Applies to the next action.", foreground="#1b6e2a")

    def start_voice(self) -> None:
        """Save, then start voice.py with no console (pythonw next to this python)."""
        try:
            voice.hotkey_codes(self.values()["voice_hotkey"])
        except ValueError as exc:
            self.status.config(text=f"Not started: {exc}", foreground="#b00020")
            return
        exe, model = voice.whisper_paths()
        if not (os.path.exists(exe) and os.path.exists(model)):
            self.status.config(text=f"Not started: whisper.cpp missing in {voice.whisper_dir()}", foreground="#b00020")
            return
        self.save()
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        here = os.path.dirname(os.path.abspath(__file__))
        subprocess.Popen([pyw if os.path.exists(pyw) else sys.executable, os.path.join(here, "voice.py")],  # noqa: S603
                         cwd=here, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        self.status.config(text=f"Voice on: hold {self.values()['voice_hotkey']}, speak, release.",
                           foreground="#1b6e2a")

    def show_numbers(self) -> None:
        try:
            mons = guard.monitors()
        except Exception as exc:  # noqa: BLE001
            self.status.config(text=f"Screens not readable: {exc}", foreground="#b00020")
            return
        for i, m in enumerate(mons, 1):
            w = tk.Toplevel(self.root)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            size = 260
            x = m["left"] + (m["width"] - size) // 2
            y = m["top"] + (m["height"] - size) // 2
            w.geometry(f"{size}x{size}+{x}+{y}")
            tk.Label(w, text=str(i), font=("Segoe UI", 140, "bold"), fg="white", bg="#1f6feb").pack(fill="both",
                                                                                               expand=True)
            w.after(2500, w.destroy)

    def _show_env(self) -> None:
        set_env = sorted(k for k in os.environ if k.startswith("LOCAL_SCREEN_") and os.environ[k]
                         and k[13:].lower() in gcconfig.DEFAULTS)
        if set_env:
            self.env_note.config(text="Environment variables win over this panel: " + ", ".join(set_env)
                                 + ". Remove them to let these settings apply.")


def _is_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def main() -> None:
    root = tk.Tk()
    Panel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
