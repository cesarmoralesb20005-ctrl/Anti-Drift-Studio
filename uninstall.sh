#!/usr/bin/env bash
set -euo pipefail

echo "Deteniendo y eliminando servicios de Anti-Drift Studio..."
for unit in xbox-antidrift.service antidrift-eq.service antidrift-mic.service antidrift-clips.service; do
    systemctl --user disable --now "$unit" >/dev/null 2>&1 || true
    rm -f "$HOME/.config/systemd/user/$unit"
done
systemctl --user daemon-reload >/dev/null 2>&1 || true

rm -f "$HOME/.local/bin/xbox-antidrift" "$HOME/.local/bin/xbox-antidrift.c" "$HOME/.local/bin/antidrift-save-clip"
rm -f "$HOME/.local/share/applications/xbox-antidrift-gui.desktop"
rm -f "$HOME/.config/autostart/xbox-antidrift-gui.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/antidrift-studio.svg"
rm -f "$HOME/.local/share/icons/hicolor/"*/apps/antidrift-studio.png

echo "Desinstalado correctamente. Tus configuraciones en ~/.config/xbox-antidrift*.conf se conservaron."
