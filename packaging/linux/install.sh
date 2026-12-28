#!/usr/bin/env bash
# Install Framework System Tool on Linux (tested target: Fedora).
#
#   packaging/linux/install.sh              install, or update after git pull
#   packaging/linux/install.sh --check      only check an existing install
#   packaging/linux/install.sh --dry-run    say what would happen, change nothing
#   packaging/linux/install.sh --yes        accept the default for every question
#   packaging/linux/install.sh --uninstall  remove
#
# Run it from a terminal: it asks for your password once, before changing
# anything, for the steps that need root. Those are the polkit policy, the
# privileged wrapper and, for a cargo build, a system copy of framework_tool.
# The application itself installs into its own pipx environment.
#
# Safe to re-run. Re-run it after a Fedora release upgrade: the pipx
# environment is tied to the Python version it was made with.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

POLICY=/usr/share/polkit-1/actions/com.mtthwbrd.framework-system-tool.policy
WRAPPER=/usr/libexec/framework-system-tool-ec
SYSTEM_COPY=/usr/local/bin/framework_tool
CARGO_COPY="$HOME/.cargo/bin/framework_tool"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP_DIR="$DATA/applications"
ICON_DIR="$DATA/icons/hicolor/scalable/apps"

MODE=install
DRY=0
YES=0
for arg in "$@"; do
    case "$arg" in
        --check) MODE=check ;;
        --uninstall) MODE=uninstall ;;
        --dry-run) DRY=1 ;;
        --yes|-y) YES=1 ;;
        -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
    esac
done

say()  { printf '==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
fail() { printf 'Problem: %s\n' "$*" >&2; exit 1; }

# Run a command, or in --dry-run only print it.
run() {
    if (( DRY )); then
        printf '    would run: %s\n' "$*"
    else
        "$@"
    fi
}

# Ask a yes/no question on the terminal. Reads /dev/tty so it still works
# when stdin is a pipe; with no terminal, or --yes, the default is taken.
ask() {
    local question=$1 default=$2 answer=""
    if (( YES )) || [[ ! -r /dev/tty ]]; then
        answer=$default
        printf '%s [%s] %s\n' "$question" "$default" "$answer"
    else
        read -r -p "$question [$default] " answer </dev/tty || answer=""
        answer=${answer:-$default}
    fi
    [[ "$answer" =~ ^[Yy] ]]
}

# The copy the wrapper will run: the first executable system location, in
# the wrapper's own order.
wrapper_tool() {
    local c
    for c in /usr/bin/framework_tool /usr/local/bin/framework_tool \
             /run/current-system/sw/bin/framework_tool /snap/bin/framework-tool; do
        [[ -x "$c" ]] && { echo "$c"; return 0; }
    done
    return 1
}

tool_version() {
    "$1" --version 2>/dev/null | sed -n 's/^[[:space:]]*Version:[[:space:]]*//p' | head -1
}

# --- check -------------------------------------------------------------------

check_install() {
    local problems=0 launcher py tool
    say "Checking the install"

    if command -v pipx >/dev/null 2>&1 && launcher="$(pipx environment --value PIPX_BIN_DIR)/framework-system-tool" \
        && [[ -x "$launcher" ]]; then
        py="$(pipx environment --value PIPX_LOCAL_VENVS)/framework-system-tool/bin/python"
        if "$py" -c "import tkinter, framework_system_tool" 2>/dev/null; then
            note "ok    application: $("$launcher" --version 2>&1)"
        else
            note "FAIL  the application's environment is broken (often after a Fedora upgrade)."
            note "      Re-run this script, or: pipx reinstall framework-system-tool"
            problems=$((problems + 1))
        fi
    else
        note "FAIL  the application is not installed with pipx"
        problems=$((problems + 1))
    fi

    if [[ -x "$WRAPPER" && -f "$POLICY" ]]; then
        note "ok    polkit policy and wrapper installed"
        if ! cmp -s "$HERE/framework-system-tool-ec" "$WRAPPER"; then
            note "WARN  the installed wrapper differs from this checkout's. Re-run this script."
        fi
    else
        note "FAIL  polkit policy or wrapper missing, so there is no EC access"
        problems=$((problems + 1))
    fi

    if tool="$(wrapper_tool)"; then
        note "ok    framework_tool for EC access: $tool ($(tool_version "$tool" || true))"
        if [[ -x "$CARGO_COPY" && "$tool" == "$SYSTEM_COPY" ]] && ! cmp -s "$CARGO_COPY" "$SYSTEM_COPY"; then
            note "WARN  ~/.cargo/bin has a different build ($(tool_version "$CARGO_COPY" || true))."
            note "      Re-run this script to copy it to $SYSTEM_COPY."
        fi
    else
        note "FAIL  framework_tool is not in a system location, so the wrapper cannot run it"
        problems=$((problems + 1))
    fi

    # Read-only and does not touch the EC: proves pkexec, the policy and the
    # wrapper work together. No password should be asked for.
    if [[ -x "$WRAPPER" ]] && tool="$(wrapper_tool)" && command -v pkexec >/dev/null 2>&1; then
        if out="$(pkexec "$WRAPPER" --version 2>&1)" && grep -q 'Version' <<<"$out"; then
            note "ok    pkexec runs the wrapper"
        else
            note "FAIL  pkexec could not run the wrapper: $(head -1 <<<"$out")"
            note "      It must run from your desktop session, not over ssh."
            problems=$((problems + 1))
        fi
    fi

    local helper
    helper="$(sed -n 's/.*"privilege_helper": *"\([^"]*\)".*/\1/p' \
        "${XDG_CONFIG_HOME:-$HOME/.config}/framework-system-tool/config.json" 2>/dev/null | head -1 || true)"
    case "$helper" in
        ""|pkexec) note "ok    privilege helper: ${helper:-automatic}" ;;
        *) note "WARN  privilege helper is '$helper'. Set it to automatic in Settings > Privileges." ;;
    esac

    if (( problems )); then
        echo "$problems problem(s) found."
        return 1
    fi
    echo "Everything is in place."
}

if [[ $MODE == check ]]; then
    check_install
    exit $?
fi

# --- uninstall ---------------------------------------------------------------

if [[ $MODE == uninstall ]]; then
    say "Removing"
    run rm -f "$DESKTOP_DIR/framework-system-tool.desktop" "$ICON_DIR/framework-system-tool.svg"
    run touch "$DATA/icons/hicolor" 2>/dev/null || true
    run sudo rm -f "$POLICY" "$WRAPPER"
    if command -v pipx >/dev/null 2>&1; then
        run pipx uninstall framework-system-tool || true
    fi
    echo "Done. Settings and history remain in ~/.config/framework-system-tool."
    [[ -x "$SYSTEM_COPY" ]] && echo "$SYSTEM_COPY was left in place; remove it with sudo rm if it is no longer wanted."
    exit 0
fi

# --- install: everything that can fail without root is checked first ---------

say "Checking what is needed"
python3 -c "import tkinter" 2>/dev/null || fail "tkinter is missing.
  Fedora:        sudo dnf install python3-tkinter
  Debian/Ubuntu: sudo apt install python3-tk"
# pip --user is refused on Fedora (PEP 668) and strands the app on the next
# Python upgrade, so pipx is required rather than a fallback.
command -v pipx >/dev/null 2>&1 || fail "pipx is missing.
  Fedora:        sudo dnf install pipx
  Debian/Ubuntu: sudo apt install pipx"
command -v pkexec >/dev/null 2>&1 || fail "pkexec is missing (Fedora: sudo dnf install polkit)."

COPY_TOOL=0
if tool="$(wrapper_tool)"; then
    note "framework_tool: $tool ($(tool_version "$tool" || true))"
    # Refresh a copy this script made earlier from a newer cargo build.
    if [[ -x "$CARGO_COPY" && "$tool" == "$SYSTEM_COPY" ]] && ! cmp -s "$CARGO_COPY" "$SYSTEM_COPY"; then
        note "~/.cargo/bin has a different build: $(tool_version "$CARGO_COPY" || true)"
        ask "Replace $SYSTEM_COPY with it?" Y && COPY_TOOL=1
    fi
elif [[ -x "$CARGO_COPY" ]]; then
    note "framework_tool is in ~/.cargo/bin, which the privileged wrapper will not run as root."
    ask "Copy it to $SYSTEM_COPY?" Y && COPY_TOOL=1
else
    note "framework_tool was not found. Host telemetry works without it; the EC pages will be empty."
    note "  Fedora (Terra repo): sudo dnf install framework-system"
    note "  Any distribution:    cargo install --locked framework_tool, then re-run this script"
fi

# --- root steps, together and before anything else changes ------------------

say "Installing the polkit policy and wrapper (needs your password)"
if (( ! DRY )); then
    [[ -r /dev/tty ]] || sudo -n true 2>/dev/null \
        || fail "sudo needs a password and there is no terminal. Run this script from a terminal."
    sudo -v </dev/tty 2>/dev/null || sudo -v
fi
run sudo install -D -m 755 "$HERE/framework-system-tool-ec" "$WRAPPER"
run sudo install -D -m 644 "$HERE/com.mtthwbrd.framework-system-tool.policy" "$POLICY"
if (( COPY_TOOL )); then
    run sudo install -D -m 755 "$CARGO_COPY" "$SYSTEM_COPY"
fi

# --- the application ---------------------------------------------------------

say "Installing the application"
# No --system-site-packages: tkinter is part of the standard library, which a
# venv always sees. --force replaces an earlier install, including one whose
# Python has gone after a release upgrade.
# pip builds in the checkout and reuses build/, so a module deleted from the
# repo could otherwise still be installed. Both folders are build output only.
run rm -rf "$ROOT/build" "$ROOT/framework_system_tool.egg-info"
run pipx install --force "$ROOT"
LAUNCHER="$(pipx environment --value PIPX_BIN_DIR)/framework-system-tool"

say "Installing the desktop entry"
run mkdir -p "$DESKTOP_DIR" "$ICON_DIR"
# Icon first: Plasma reads a new entry straight away and caches a missing
# icon. Touching the icon folders is what makes KDE's icon cache look again.
run install -m 644 "$ROOT/packaging/app.svg" "$ICON_DIR/framework-system-tool.svg"
run touch "$DATA/icons" "$DATA/icons/hicolor"
# Absolute Exec path: ~/.local/bin is not reliably on the desktop session's
# PATH, so a bare command name can leave the launcher doing nothing.
if (( DRY )); then
    note "would write $DESKTOP_DIR/framework-system-tool.desktop with Exec=$LAUNCHER"
else
    sed "s|^Exec=.*|Exec=$LAUNCHER|" "$HERE/framework-system-tool.desktop" \
        > "$DESKTOP_DIR/framework-system-tool.desktop"
    chmod 644 "$DESKTOP_DIR/framework-system-tool.desktop"
fi
if command -v update-desktop-database >/dev/null; then
    run update-desktop-database "$DESKTOP_DIR" || true
fi

echo
if (( DRY )); then
    echo "Dry run: nothing was changed."
    exit 0
fi
check_install || true
echo
echo "Launch Framework System Tool from the app menu. EC access goes through"
echo "pkexec automatically; nothing needs setting in the app."
