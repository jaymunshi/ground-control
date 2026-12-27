"""Voice checks: hotkey parsing and text cleanup offline; with whisper.cpp installed, a synthesized sentence
(Windows speech, no microphone) must come back word for word. Run: python tests/test_voice.py"""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import voice  # noqa: E402

SENTENCE = "Open the Winter Garden and walk up the grand staircase."


def test_offline():
    assert voice.hotkey_codes("ctrl+alt+space") == [0x11, 0x12, 0x20]
    assert voice.hotkey_codes("F9") == [0x78]
    assert voice.hotkey_codes("ctrl + shift + v") == [0x11, 0x10, ord("V")]
    for bad in ("ctrl+banana", "", "ctrl+"):
        try:
            voice.hotkey_codes(bad)
            raise AssertionError(f"{bad!r} should be refused")
        except ValueError:
            pass
    assert voice.clean("  [BLANK_AUDIO]\n hello   world \n") == "hello world"
    assert voice.clean("[BLANK_AUDIO]") == ""


def test_whisper():
    exe, model = voice.whisper_paths()
    if not (os.path.exists(exe) and os.path.exists(model)):
        print("skip test_whisper: whisper.cpp not installed")
        return
    wav = os.path.join(tempfile.mkdtemp(), "say.wav")
    ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
          "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono); "
          f"$s.SetOutputToWaveFile('{wav}',$f); $s.Speak('{SENTENCE}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True, timeout=60)  # noqa: S603,S607
    words = lambda t: re.findall(r"[a-z]+", t.lower())  # noqa: E731
    got = voice.transcribe(wav)
    assert words(got) == words(SENTENCE), got


if __name__ == "__main__":
    for t in (test_offline, test_whisper):
        t()
        print("ok", t.__name__)
    print("PASS")
