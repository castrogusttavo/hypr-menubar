#!/bin/sh
# Switches the system between light and dark and points the bar at the matching theme.
#   theme.sh [toggle|apply]
set -eu
waybar="$HOME/.config/waybar"
current=$(gsettings get org.gnome.desktop.interface color-scheme)
if [ "${1:-apply}" = toggle ]; then
  case $current in
    *prefer-light*) current="'prefer-dark'" ;;
    *) current="'prefer-light'" ;;
  esac
  gsettings set org.gnome.desktop.interface color-scheme "$(echo "$current" | tr -d "'")"
fi
case $current in
  *prefer-light*) ln -sfn "$waybar/theme-light.css" "$waybar/theme.css" ;;
  *) ln -sfn "$waybar/theme-dark.css" "$waybar/theme.css" ;;
esac
