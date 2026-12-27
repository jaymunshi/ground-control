"""Ground Control voice: hold the push-to-talk hotkey, speak, release; the words are typed where your cursor is.

Speech is transcribed on this PC by whisper.cpp (one CPU thread, so the laptop stays cool) and pasted into
the focused window, for example the Claude Code prompt. Enter is never pressed: you read the text and send it.
Voice never confirms an action: the agent's confirmations stay a real mouse click.
Run: <venv pythonw> server/voice.py   (the control panel's "Start voice" button does this)
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
import wave

import gcconfig

RATE = 16000
MIN_S, MAX_S = 0.4, 60.0
POLL_MS = 30
WHISPER_TIMEOUT_S = 120
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "space": 0x20, "tab": 0x09, "enter": 0x0D,
      "capslock": 0x14, "insert": 0x2D, "pause": 0x13, "scrolllock": 0x91,
      **{f"f{i}": 0x6F + i for i in range(1, 25)}}


def whisper_dir() -> str:
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ground-control", "whisper")


def whisper_paths() -> tuple[str, str]:
    d = whisper_dir()
    return os.path.join(d, "bin", "Release", "whisper-cli.exe"), os.path.join(d, "ggml-base.en.bin")


def hotkey_codes(text: str) -> list[int]:
    """'ctrl+alt+space' -> virtual-key codes. Raises ValueError for a name it does not know."""
    codes = []
    for part in text.lower().replace(" ", "").split("+"):
        if part in VK:
            codes.append(VK[part])
        elif len(part) == 1 and part.isalnum():
            codes.append(ord(part.upper()))
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {text!r}")
    if not codes:
        raise ValueError("empty hotkey")
    return codes


def clean(text: str) -> str:
    """whisper output -> one line: drop blank-audio markers and squeeze spaces."""
    out = " ".join(text.replace("[BLANK_AUDIO]", " ").split())
    return "" if out in ("[ Silence ]", "(silence)") else out


def transcribe(wav_path: str) -> str:
    exe, model = whisper_paths()
    if not (os.path.exists(exe) and os.path.exists(model)):
        raise FileNotFoundError(f"whisper.cpp not found in {whisper_dir()} (see README, Voice)")
    r = subprocess.run([exe, "-m", model, "-f", wav_path, "-t", "1", "-l", "en", "-nt", "-np"],  # noqa: S603
                       capture_output=True, text=True, timeout=WHISPER_TIMEOUT_S, check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return clean(r.stdout)


def write_wav(path: str, frames: bytes) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)


def paste(text: str) -> None:
    """Put text on the clipboard and press Ctrl+V in the focused window (no Enter)."""
    import pyautogui
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    pyautogui.hotkey("ctrl", "v")


class Voice:
    """A small Tk loop: poll the hotkey, record while held, transcribe and paste on release."""

    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.codes = hotkey_codes(gcconfig.get("voice_hotkey"))
        self.root = tk.Tk()
        self.root.withdraw()
        self.badge = tk.Toplevel(self.root)
        self.badge.overrideredirect(True)
        self.badge.attributes("-topmost", True)
        self.label = tk.Label(self.badge, text="", font=("Segoe UI", 12, "bold"), fg="white", bg="#1f6feb",
                              padx=14, pady=6)
        self.label.pack()
        self.badge.withdraw()
        self.stream = None
        self.chunks: list[bytes] = []
        self.started = 0.0
        self.wait_release = False  # after the 60 s cap, a still-held hotkey must be released before a new take

    def held(self) -> bool:
        state = ctypes.windll.user32.GetAsyncKeyState
        return all(state(c) & 0x8000 for c in self.codes)

    def show(self, text: str, colour: str = "#1f6feb") -> None:
        self.label.config(text=text, bg=colour)
        self.badge.update_idletasks()
        w, h = self.badge.winfo_reqwidth(), self.badge.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.badge.geometry(f"+{(sw - w) // 2}+{sh - h - 90}")
        self.badge.deiconify()

    def start(self) -> None:
        import sounddevice as sd
        self.chunks = []
        self.started = time.monotonic()
        self.stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16",
                                        callback=lambda data, _n, _t, _s: self.chunks.append(bytes(data)))
        self.stream.start()
        self.show("Listening... release to type")

    def stop(self) -> None:
        self.stream.stop()
        self.stream.close()
        self.stream = None
        took = time.monotonic() - self.started
        if took < MIN_S:
            self.badge.withdraw()
            return
        self.show("Transcribing...", "#6e40c9")
        self.root.update()
        fd, path = tempfile.mkstemp(suffix=".wav", prefix="gc-voice-")
        os.close(fd)
        try:
            write_wav(path, b"".join(self.chunks))
            text = transcribe(path)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            self.show(f"Voice failed: {type(exc).__name__}", "#b00020")
            self.root.after(2500, self.badge.withdraw)
            return
        finally:
            os.remove(path)
        self.badge.withdraw()
        if text:
            paste(text)

    def tick(self) -> None:
        down = self.held()
        if not down:
            self.wait_release = False
        if down and self.stream is None and not self.wait_release:
            self.start()
        elif self.stream is not None and (not down or time.monotonic() - self.started > MAX_S):
            self.wait_release = down
            self.stop()
        self.root.after(POLL_MS, self.tick)

    def run(self) -> None:
        self.root.after(POLL_MS, self.tick)
        self.root.mainloop()


def main() -> int:
    if "--file" in sys.argv:  # transcribe a wav and print it (tests, troubleshooting)
        print(transcribe(sys.argv[sys.argv.index("--file") + 1]))
        return 0
    Voice().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
