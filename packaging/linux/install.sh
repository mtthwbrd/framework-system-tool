#!/usr/bin/env bash
# Install Framework System Tool on Linux (tested target: Fedora).
#
#   packaging/linux/install.sh              install
#   packaging/linux/install.sh --uninstall  remove
#
# The application installs into its own environment with pipx, so a Fedora
# upgrade that moves to a new Python does not strand it. Only the polkit
# policy, the privileged wrapper and (if needed) a system copy of
# framework_tool need root.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

POLICY=/usr/share/polkit-1/actions/com.mtthwbrd.framework-system-tool.policy
WRAPPER=/usr/libexec/framework-system-tool-ec
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP_DIR="$DATA/applications"
ICON_DIR="$DATA/icons/hicolor/scalable/apps"

if [[ "${1:-}" == "--uninstall" ]]; then
    echo "==> Removing"
    rm -f "$DESKTOP_DIR/framework-system-tool.desktop" "$ICON_DIR/framework-system-tool.svg"
    sudo rm -f "$POLICY" "$WRAPPER"
    if command -v pipx >/dev/null 2>&1; then
        pipx uninstall framework-system-tool || true
    else
        python3 -m pip uninstall -y framework-system-tool || true
    fi
    echo "Done. Settings and history remain in ~/.config/framework-system-tool."
    exit 0
fi

echo "==> Checking dependencies"
python3 -c "import tkinter" 2>/dev/null || {
    echo "tkinter is missing. Install it first:"
    echo "  Fedora:        sudo dnf install python3-tkinter"
    echo "  Debian/Ubuntu: sudo apt install python3-tk"
    exit 1
}

# framework_tool has to be in a root-owned location for the privileged
# wrapper to use it. A cargo build lives in ~/.cargo/bin, which the wrapper
# refuses on purpose, so offer to copy it.
if [[ ! -x /usr/bin/framework_tool && ! -x /usr/local/bin/framework_tool ]]; then
    if [[ -x "$HOME/.cargo/bin/framework_tool" ]]; then
        echo "framework_tool is in ~/.cargo/bin, which the privileged wrapper will not run."
        read -r -p "Copy it to /usr/local/bin? [Y/n] " answer
        if [[ "${answer:-Y}" =~ ^[Yy]$ ]]; then
            sudo install -m 755 "$HOME/.cargo/bin/framework_tool" /usr/local/bin/framework_tool
        fi
    else
        echo "framework_tool was not found. Install it with one of:"
        echo "  Fedora (Terra repo): sudo dnf install framework-system"
        echo "  Any distribution:    cargo install --locked framework_tool, then re-run this script"
        echo "Continuing: host telemetry works without it."
    fi
fi

echo "==> Installing the application"
if command -v pipx >/dev/null 2>&1; then
    # --system-site-packages so the venv can see the distribution's tkinter.
    pipx install --force --system-site-packages "$ROOT"
    LAUNCHER="$(pipx environment --value PIPX_BIN_DIR)/framework-system-tool"
else
    echo "pipx not found (Fedora: sudo dnf install pipx). Falling back to a user install."
    python3 -m pip install --user --upgrade "$ROOT"
    LAUNCHER="$(python3 -m site --user-base)/bin/framework-system-tool"
fi

echo "==> Installing the desktop entry"
mkdir -p "$DESKTOP_DIR" "$ICON_DIR"
# Absolute Exec path: ~/.local/bin is not reliably on the desktop session's
# PATH, so a bare command name can leave the launcher doing nothing.
sed "s|^Exec=.*|Exec=$LAUNCHER|" "$HERE/framework-system-tool.desktop" \
    > "$DESKTOP_DIR/framework-system-tool.desktop"
chmod 644 "$DESKTOP_DIR/framework-system-tool.desktop"
install -m 644 "$ROOT/packaging/app.svg" "$ICON_DIR/framework-system-tool.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$DESKTOP_DIR" || true

echo "==> Installing the polkit policy and wrapper (needs root)"
sudo install -D -m 755 "$HERE/framework-system-tool-ec" "$WRAPPER"
sudo install -D -m 644 "$HERE/com.mtthwbrd.framework-system-tool.policy" "$POLICY"

echo
echo "Done. Launch Framework System Tool from the app menu."
echo "In Settings > Privileges, set the helper to pkexec so EC reads are"
echo "authorised without running the whole application as root."
