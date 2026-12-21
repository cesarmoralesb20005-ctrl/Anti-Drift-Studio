#!/usr/bin/env bash
set -euo pipefail

echo "Deteniendo y eliminando servicios de Anti-Drift Studio..."
for unit in xbox-antidrift.service antidrift-eq.service antidrift-mic.service antidrift-clips.service b7rl-overlay.service; do
    systemctl --user disable --now "$unit" >/dev/null 2>&1 || true
    rm -f "$HOME/.config/systemd/user/$unit"
done
systemctl --user daemon-reload >/dev/null 2>&1 || true

rm -f "$HOME/.local/bin/xbox-antidrift" "$HOME/.local/bin/xbox-antidrift.c" "$HOME/.local/bin/antidrift-save-clip"
rm -f "$HOME/.local/share/applications/xbox-antidrift-gui.desktop"
rm -f "$HOME/.config/autostart/xbox-antidrift-gui.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/antidrift-studio.svg"
rm -f "$HOME/.local/share/icons/hicolor/"*/apps/antidrift-studio.png
rm -f "$HOME/.config/environment.d/xbox-antidrift.conf" "$HOME/.config/environment.d/xbox-antidrift-mangohud.conf"
rm -f "$HOME/.config/systemd/user/"*.service.d/90-antidrift-no-mangohud.conf
rmdir "$HOME/.config/systemd/user/"*.service.d >/dev/null 2>&1 || true
systemctl --user daemon-reload >/dev/null 2>&1 || true
systemctl --user unset-environment SDL_GAMECONTROLLER_IGNORE_DEVICES PROTON_DISABLE_HIDRAW MANGOHUD >/dev/null 2>&1 || true
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true

echo "Desinstalado correctamente. Se restauraron los filtros de mando/entorno y se conservaron tus configuraciones en ~/.config/xbox-antidrift*.conf."
