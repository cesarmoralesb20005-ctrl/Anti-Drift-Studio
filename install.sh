#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"
APPS_DIR="$HOME/.local/share/applications"
MODELS_DIR="$HOME/.local/share/antidrift-studio/models"

echo "=== Instalador de Anti-Drift Studio (Universal Linux) ==="

run_as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    elif command -v pkexec >/dev/null 2>&1 && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; } && ! [ -t 0 ]; then
        pkexec "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    else
        echo "Error: se requieren permisos root/sudo para instalar: $*" >&2
        exit 1
    fi
}

install_system_packages() {
    local id_line=""
    if [ -r /etc/os-release ]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        id_line="${ID:-} ${ID_LIKE:-}"
    fi

    if command -v apt-get >/dev/null 2>&1; then
        echo "Distro Debian/Ubuntu detectada: instalando paquetes base..."
        run_as_root apt-get update
        run_as_root apt-get install -y \
            gcc libc6-dev python3 python3-venv python3-pip \
            flatpak pulseaudio-utils pipewire-bin libspeexdsp1 \
            libxcb-cursor0 libegl1 libgl1 curl unzip
    elif command -v pacman >/dev/null 2>&1; then
        echo "Distro Arch/CachyOS/Manjaro detectada: instalando paquetes base..."
        local pacman_pkgs=(
            gcc python libpulse pipewire speexdsp
            libxcb xcb-util-cursor libglvnd curl unzip
        )
        if pacman -Si gpu-screen-recorder >/dev/null 2>&1; then
            pacman_pkgs+=(gpu-screen-recorder)
        else
            pacman_pkgs+=(flatpak)
        fi
        run_as_root pacman -S --needed --noconfirm "${pacman_pkgs[@]}"
    elif command -v dnf >/dev/null 2>&1; then
        echo "Distro Fedora/RHEL detectada: instalando paquetes base..."
        run_as_root dnf install -y \
            gcc python3 python3-pip flatpak pulseaudio-utils pipewire-utils speexdsp \
            xcb-util-cursor mesa-libEGL mesa-libGL curl unzip
    elif command -v zypper >/dev/null 2>&1; then
        echo "Distro openSUSE detectada: instalando paquetes base..."
        run_as_root zypper --non-interactive install \
            gcc python3 python3-pip flatpak pulseaudio-utils pipewire-tools speexdsp \
            libxcb-cursor0 Mesa-libEGL1 Mesa-libGL1 curl unzip
    elif command -v xbps-install >/dev/null 2>&1; then
        echo "Distro Void Linux detectada: instalando paquetes base..."
        run_as_root xbps-install -Sy \
            gcc python3 python3-pip flatpak pulseaudio-utils pipewire speexdsp \
            xcb-util-cursor MesaLib curl unzip
    elif command -v apk >/dev/null 2>&1; then
        echo "Distro Alpine detectada: instalando paquetes base..."
        run_as_root apk add \
            gcc musl-dev python3 py3-pip flatpak pulseaudio-utils pipewire speexdsp \
            xcb-util-cursor mesa-egl mesa-gl curl unzip
    else
        echo "Distro no reconocida automáticamente ($id_line). Instala manualmente: gcc, python3, flatpak, pulseaudio-utils." >&2
        exit 1
    fi
}

echo "[0/5] Comprobando dependencias del sistema..."
NEED_SYS=0
for cmd in gcc python3 pactl; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        NEED_SYS=1
    fi
done
if ! command -v parec >/dev/null 2>&1 && ! command -v pw-record >/dev/null 2>&1; then
    NEED_SYS=1
fi
if [ ! -e /usr/lib/libspeexdsp.so.1 ] && [ ! -e /usr/lib64/libspeexdsp.so.1 ] && [ ! -e /usr/lib/x86_64-linux-gnu/libspeexdsp.so.1 ]; then
    NEED_SYS=1
fi
if command -v python3 >/dev/null 2>&1 && ! python3 -c "import venv" >/dev/null 2>&1; then
    NEED_SYS=1
fi
if [ "$NEED_SYS" -eq 1 ]; then
    install_system_packages
fi

mkdir -p "$BIN_DIR" "$SYSTEMD_USER_DIR" "$APPS_DIR" "$MODELS_DIR" "$HOME/.config"

echo "[1/5] Compilando servicio universal anti-drift..."
gcc -O2 -Wall -Wextra "$PROJECT_DIR/daemon/xbox-antidrift.c" -o "$BIN_DIR/xbox-antidrift" -lm
cp "$PROJECT_DIR/daemon/xbox-antidrift.c" "$BIN_DIR/xbox-antidrift.c"

install -m 0755 "$PROJECT_DIR/scripts/antidrift-save-clip" "$BIN_DIR/antidrift-save-clip"

echo "[2/5] Configurando servicio systemd --user..."
cat > "$SYSTEMD_USER_DIR/xbox-antidrift.service" <<EOF
[Unit]
Description=Universal Controller Anti-Drift & Macro Virtual Pad
After=graphical-session.target

[Service]
ExecStart=%h/.local/bin/xbox-antidrift
Restart=always
RestartSec=2

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
    systemctl --user enable --now xbox-antidrift.service || true
    systemctl --user restart xbox-antidrift.service || true
fi

_venv_healthy() {
    local vpy="$PROJECT_DIR/.venv/bin/python"
    [ -x "$vpy" ] || return 1
    local sys_mm
    sys_mm="$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || echo "")"
    [ -n "$sys_mm" ] || return 1
    "$vpy" -c "import sys, pip; sys.exit(0 if f'{sys.version_info[0]}.{sys.version_info[1]}' == sys.argv[1] else 1)" "$sys_mm" >/dev/null 2>&1
}

echo "[3/5] Preparando entorno Python (PySide6, Vosk, Jeepney)..."
if python3 -c "import PySide6.QtWidgets, PySide6.QtQuickWidgets, PySide6.QtQuick3D, vosk, jeepney" >/dev/null 2>&1; then
    echo "Dependencias Python ya disponibles en el sistema."
else
    if ! _venv_healthy; then
        if [ -d "$PROJECT_DIR/.venv" ]; then
            echo "Entorno .venv desactualizado (ej. actualización de Python del sistema); recreando..."
            rm -rf "$PROJECT_DIR/.venv"
        fi
        python3 -m venv "$PROJECT_DIR/.venv"
    fi
    "$PROJECT_DIR/.venv/bin/pip" install --upgrade pip || true
    "$PROJECT_DIR/.venv/bin/pip" install -r "$PROJECT_DIR/requirements.txt"
fi

CLIPS_PY="$PROJECT_DIR/.venv/bin/python"
if [ ! -x "$CLIPS_PY" ]; then
    CLIPS_PY="$(command -v python3)"
fi
cat > "$SYSTEMD_USER_DIR/antidrift-clips.service" <<EOF
[Unit]
Description=Anti-Drift Studio Clips, Hotkeys & Voice Daemon
After=graphical-session.target plasma-workspace.target pipewire.service pipewire-pulse.service wireplumber.service
PartOf=graphical-session.target

[Service]
Type=simple
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin
WorkingDirectory=$PROJECT_DIR
ExecStart=$CLIPS_PY -m antidrift.clips.daemon
Restart=on-failure
RestartSec=2

[Install]
WantedBy=graphical-session.target default.target
EOF

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XDG_SESSION_TYPE XDG_CURRENT_DESKTOP XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS >/dev/null 2>&1 || true
    systemctl --user daemon-reload || true
    systemctl --user enable --now antidrift-clips.service || true
    systemctl --user restart antidrift-clips.service || true
fi

echo "[4/5] Verificando motor de Clips (GPU Screen Recorder) y modelo de voz..."
if ! command -v gpu-screen-recorder >/dev/null 2>&1; then
    if command -v pacman >/dev/null 2>&1 && pacman -Si gpu-screen-recorder >/dev/null 2>&1; then
        echo "Instalando GPU Screen Recorder nativo desde pacman..."
        run_as_root pacman -S --needed --noconfirm gpu-screen-recorder || echo "Aviso: podrás instalar gpu-screen-recorder luego desde la pestaña Clips."
    elif command -v flatpak >/dev/null 2>&1; then
        if ! flatpak info com.dec05eba.gpu_screen_recorder >/dev/null 2>&1; then
            echo "Instalando GPU Screen Recorder (Flatpak usuario)..."
            flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo || true
            flatpak install --user -y flathub com.dec05eba.gpu_screen_recorder || echo "Aviso: podrás instalarlo luego desde la pestaña Clips."
        fi
    else
        echo "Aviso: instala 'gpu-screen-recorder' o 'flatpak' para usar la sección Clips."
    fi
fi

if [ ! -d "$MODELS_DIR/vosk-model-small-es-0.42" ]; then
    echo "Descargando modelo de voz offline español (~38 MB)..."
    "$CLIPS_PY" -m antidrift.deps --install || true
fi

chmod +x "$PROJECT_DIR/run.sh"

echo "[5/5] Instalando icono oficial y acceso directo en el menú de aplicaciones..."
ICON_SVG_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
ICON_PNG_DIR="$HOME/.local/share/icons/hicolor/512x512/apps"
mkdir -p "$ICON_SVG_DIR" "$ICON_PNG_DIR"
if [ -f "$PROJECT_DIR/assets/antidrift-studio.svg" ]; then
    install -m 0644 "$PROJECT_DIR/assets/antidrift-studio.svg" "$ICON_SVG_DIR/antidrift-studio.svg"
fi
if [ -f "$PROJECT_DIR/assets/antidrift-studio.png" ]; then
    install -m 0644 "$PROJECT_DIR/assets/antidrift-studio.png" "$ICON_PNG_DIR/antidrift-studio.png"
fi
cat > "$APPS_DIR/xbox-antidrift-gui.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Anti-Drift Studio
Comment=Calibración universal, macros, baja latencia y clips por voz
Exec=$PROJECT_DIR/run.sh
Icon=antidrift-studio
Terminal=false
Categories=Utility;Game;Settings;
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi

if [ ! -f /etc/udev/rules.d/70-antidrift-mouse.rules ]; then
    echo "Configurando permisos udev para Mouse Attack Shark X8 SE (1d57:fa60)..."
    run_as_root bash -c 'cat > /etc/udev/rules.d/70-antidrift-mouse.rules <<RULE
# Anti-Drift Studio: acceso de usuario a ratones Attack Shark X8 SE (hidraw)
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="1d57", MODE="0660", TAG+="uaccess"
RULE
chmod 0644 /etc/udev/rules.d/70-antidrift-mouse.rules && udevadm control --reload-rules && udevadm trigger --subsystem-match=hidraw' || echo "Aviso: podrás dar permisos udev al ratón luego desde la pestaña Mouse (X8 SE)."
fi

if [ ! -e /dev/uinput ] || [ ! -w /dev/uinput ] || ! id -nG 2>/dev/null | tr ' ' '\n' | grep -qx "input"; then
    echo ""
    echo "AVISO: Verifica permisos de /dev/uinput o pertenencia al grupo 'input' para leer mandos:"
    echo "  sudo modprobe uinput && echo 'uinput' | sudo tee /etc/modules-load.d/antidrift-uinput.conf && echo 'KERNEL==\"uinput\", MODE=\"0660\", GROUP=\"input\", TAG+=\"uaccess\"' | sudo tee /etc/udev/rules.d/99-antidrift-uinput.rules && sudo usermod -aG input \"\$USER\" && sudo udevadm control --reload-rules && sudo udevadm trigger"
fi

echo ""
echo "Instalación completada. Ejecuta '$PROJECT_DIR/run.sh' o abre 'Anti-Drift Studio' desde tu menú."
