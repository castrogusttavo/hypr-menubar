#!/usr/bin/env bash
# One-time setup of what the bar's hotspot needs: addresses, NAT and two firewall rules.
#
#   sudo hotspot-setup.sh
#   sudo hotspot-setup.sh --remove
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run it with sudo" >&2; exit 2; }
network=/etc/systemd/network/10-hotspot.network
subnet=10.42.0.0/24
wlan=$(basename "$(compgen -G '/sys/class/net/wl*' | head -n1)")

if [[ ${1:-} == --remove ]]; then
  rm -f -- "$network"
  networkctl reload
  if command -v ufw >/dev/null; then
    ufw delete allow in on "$wlan" to any port 67 proto udp || true
    ufw route delete allow in on "$wlan" from "$subnet" || true
  fi
  exit 0
fi

# only while the card is an access point: joining networks keeps using 20-wlan.network
cat > "$network" <<NET
[Match]
Name=wl*
WLANInterfaceType=ap

[Network]
Address=10.42.0.1/24
DHCPServer=yes
IPMasquerade=ipv4

[DHCPServer]
DNS=1.1.1.1 9.9.9.9
NET
chmod 644 "$network"
networkctl reload

if command -v ufw >/dev/null; then
  ufw allow in on "$wlan" to any port 67 proto udp comment 'hotspot dhcp'
  # limited to the hotspot's addresses, so hosts on a Wi-Fi you join cannot route through you
  ufw route allow in on "$wlan" from "$subnet" comment 'hotspot sharing'
fi
echo "ready: the bar can turn the hotspot on"
