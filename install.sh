#!/usr/bin/env bash
# Installs the bar for the current user. An existing Waybar configuration is moved aside.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
config=$HOME/.config/waybar
fonts=$HOME/.local/share/fonts

if [[ -e $config ]]; then
  backup=$config.bak-$(date +%Y%m%d-%H%M%S)
  mv -- "$config" "$backup"
  echo "your previous configuration is in $backup"
fi
mkdir -p "$config" "$fonts" "$HOME/.config/hypr/scripts"
cp -- "$here"/waybar/* "$config/"
chmod +x "$config/hotspot-setup.sh"
ln -sfn "$config/theme-dark.css" "$config/theme.css"

# keep a Pro font you have built yourself
[[ -e $fonts/busca-icons.ttf ]] || cp -- "$here/fonts/busca-icons.ttf" "$fonts/"
fc-cache -f "$fonts"

[[ -e $HOME/.config/hypr/scripts/theme.sh ]] || install -m 755 "$here/scripts/theme.sh" "$HOME/.config/hypr/scripts/theme.sh"
python3 "$config/wallcolor.py"

echo "installed. Add the lines in $here/hypr/rules.lua to your Hyprland config, then start waybar."
