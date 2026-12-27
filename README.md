# hypr-menubar

A macOS-like top bar for Hyprland: a Waybar configuration with its own menus.
Pair it with [hypr-island](https://github.com/castrogusttavo/hypr-island) for the animated island in the middle.

**[See it →](https://castrogusttavo.github.io/hypr-menubar/)**

![The island's panel](docs/img/island-panel.png)

| | | |
|---|---|---|
| ![Control center](docs/img/menu-control.png) | ![Docker](docs/img/menu-docker.png) | ![System](docs/img/menu-system.png) |

## What is in it

- **Left:** workspace number, focused app, `File`.
- **Right:** control center, battery and date. A chevron reveals the rest; a middle click pins an item.
- **Control center:** Wi-Fi, Bluetooth, dark mode, focus, volume, brightness, now playing.
- **System:** temperatures, CPU and GPU graphs, memory, uptime.
- **Docker:** containers by compose project; start, stop, restart, logs, shell. It never removes anything.
- **Ports:** what is listening; open, copy, or kill with a second click to confirm.
- **Hotspot:** the Wi-Fi card as an access point.
- **Wi-Fi, Bluetooth, battery, calendar**, night light, and a text colour picked from your wallpaper.
- **The island's panel:** player, three notes kept in memory (Ctrl+B, I, U, Shift+S) and a camera mirror.

## Install

Arch packages:

```sh
sudo pacman -S waybar python-gobject python-cairo gtk3 gtk-layer-shell playerctl swaync \
    iwd bluez-utils wireplumber brightnessctl power-profiles-daemon upower wl-clipboard
# optional: docker ffmpeg (mirror) hyprsunset (night light) hyprpaper ghostty (Docker logs and shell)
```

```sh
git clone https://github.com/castrogusttavo/hypr-menubar
./hypr-menubar/install.sh
```

The installer moves an existing `~/.config/waybar` aside first. Then add [`hypr/rules.lua`](hypr/rules.lua)
to your Hyprland config. It is written for Hyprland's Lua configuration.

### Hotspot

```sh
sudo ~/.config/waybar/hotspot-setup.sh      # --remove undoes it
```

It installs a `systemd-networkd` file for the access point (DHCP and NAT) and two `ufw` rules.
Many cards cannot stay on Wi-Fi while being a hotspot; then sharing needs a cable or USB tethering.

## Icons

The bundled font is built from [Hugeicons](https://hugeicons.com) Free (MIT).
With a Hugeicons Pro license you can build it from a Pro set instead, for your own machine:

```sh
cd design && npm install
npm install --no-save @hugeicons-pro/core-solid-rounded    # needs your token in .npmrc
ICONS=@hugeicons-pro/core-solid-rounded node icons.mjs ~/.local/share/fonts/busca-icons.ttf
```

Do not commit or share a font built from Pro icons.

## Notes

- `scripts/screenshots.py` redraws the menu pictures in `docs/img` with invented data (needs `sway` and `grim`).
- Some code comments are still in Portuguese.
- The camera is only on while you click the mirror.

## License

MIT. Icons © Hugeicons, under their free license.
