# Ground Control on Linux (preview)

The same server, tools and refusals as on Windows, for **X11 desktops**: Xfce, Cinnamon (Linux Mint), MATE, and KDE or others in an X11 session.

**Wayland is not supported.** It keeps programs from seeing and controlling other windows, and the stop key and the Allow dialog could not be trusted there. In a Wayland session every tool replies `NOT DONE` and says so. Recent Ubuntu and Fedora use Wayland by default: choose an X11 (Xorg) session on the login screen if your system offers one.

## Set up

```
git clone https://github.com/jaymunshi/ground-control.git
cd ground-control
sh setup.sh
```

`setup.sh` never uses `sudo`. If system packages are missing it prints one `apt install` line for you to run. Then it makes `.venv`, installs the Python packages and prints the `claude mcp add` command. Restart Claude Code and ask for something: *"Open the text editor and type a shopping list."*

## What works

| | How |
|---|---|
| Reading windows, buttons, fields, menus, web pages | AT-SPI, the interface that Linux screen readers use |
| Buttons, links, check boxes, menus | Pressed directly where the program allows; your mouse stays yours |
| Typing, keys, drags, other clicks | Real input: it waits for a gap in your activity, then gives focus and pointer back |
| One pinned work screen | The same rule as on Windows |
| Ctrl+Alt+Q stop, status strip, ghost cursor | Yes |
| Allow dialog | Accepts only clicks that the X server reports from a real device. Clicks from xdotool, PyAutoGUI or Ground Control itself do not count |
| Buy, send, delete, download, programs | Refused, as on Windows. Also programs and scripts without a file ending |
| Text inside pictures | With Tesseract (`sudo apt install tesseract-ocr`) |

Extra refusals on Linux: typing into a terminal, opening files from a file manager (use `open_app` with the file's path), and password prompts of the system or a password manager, which are never read at all.

## Not on Linux yet

Saved jobs, the control panel, voice and the office VM. Change settings with `LOCAL_SCREEN_*` environment variables or in `~/.config/ground-control/settings.json` (see [configuration](configuration.md)).

## Known limits

- **GTK 4 menus:** with GTK 4.14 (Ubuntu 24.04, Mint 22) most items in a pop-up menu have no name. They are not listed, because Ground Control does not click what it cannot name. Keyboard shortcuts work.
- **Dialogs in GTK 3 programs:** a button pressed directly that opens a dialog can freeze the program's accessibility. Ground Control notices, closes that dialog with Esc and uses the real mouse.
- **Firefox and Chromium** are started with accessibility on. If yours was already running without it, its pages may not be readable: close it and let Ground Control open it.
- **Remote desktops:** a VNC server that sends input through XTEST (x11vnc does) looks synthetic, so **Allow** cannot be clicked from there.
- A program with permission to create input devices (`/dev/uinput`, normally root only) can look like a real mouse.

## Tested

On 2026-12-30, Ubuntu 24.04 packages, on a virtual X11 desktop (Openbox): Mousepad, GNOME Text Editor, Galculator, LibreOffice Calc and GNOME Web (Epiphany). **Not tested yet:** Firefox, Chrome, a full desktop such as Xfce or Cinnamon on a real PC, two screens, and KDE programs. Reports are welcome.

Run the checks yourself; they use a throwaway screen, not yours:

```
sudo apt install xvfb xserver-xephyr openbox dbus-x11 mousepad gnome-text-editor galculator libreoffice-calc epiphany-browser zenity
tests/linux/desktop.sh .venv/bin/python tests/linux/live.py . safety
```

Groups: `text`, `gtk4`, `calc`, `sheet`, `web`, `safety`, `beside`.
