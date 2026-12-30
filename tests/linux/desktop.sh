#!/bin/bash
# A throwaway X11 desktop for the live tests:  tests/linux/desktop.sh python tests/linux/live.py . safety
# An X server (Xephyr) runs inside another (Xvfb): input sent to the outer one reaches the inner one as a real
# device, so tests can tell a "hand" from a synthetic click. Needs: xvfb xserver-xephyr openbox dbus-x11 at-spi2-core
set -u
N=${GC_TEST_DISPLAY:-90}
unset WAYLAND_DISPLAY XDG_SESSION_TYPE
export NO_AT_BRIDGE=0 LIBGL_ALWAYS_SOFTWARE=1
HOME_DIR=$(mktemp -d); mkdir -p "$HOME_DIR/Downloads" "$HOME_DIR/run"; chmod 700 "$HOME_DIR/run"
export HOME=$HOME_DIR XDG_RUNTIME_DIR=$HOME_DIR/run
Xvfb ":$N" -screen 0 1600x1000x24 -nolisten tcp >/dev/null 2>&1 & OUTER=$!
sleep 1
DISPLAY=":$N" Xephyr ":$((N + 1))" -screen 1600x1000 -nolisten tcp >/dev/null 2>&1 & INNER=$!
sleep 1.5
export GC_OUTER_DISPLAY=":$N" DISPLAY=":$((N + 1))"
dbus-run-session -- bash -c 'openbox >/dev/null 2>&1 & W=$!; sleep 0.7; "$@"; R=$?; kill $W; exit $R' _ "$@"
R=$?
kill $INNER $OUTER 2>/dev/null
exit $R
