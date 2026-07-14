#!/bin/bash

pkill -9 wifiMonitorApp
pkill -9 wifimonitorApp
pkill -9 aws-iot
pkill -9 RiotApp
systemctl stop stinger-iot

dhclient -r wlan0 

rfkill unblock wifi
rfkill list

cat << 'EOF' > /tmp/hostapd.conf
interface=wlan0
driver=nl80211
ssid=MySTM32AP
hw_mode=g
channel=6
macaddr_acl=0
auth_algs=1
ignore_broadcast_ssid=0
wpa=2
wpa_passphrase=MyPassword123
wpa_key_mgmt=WPA-PSK
wpa_pairwise=TKIP
rsn_pairwise=CCMP
EOF

hostapd /tmp/hostapd.conf &

cat << 'EOF' > /tmp/udhcpd.conf
start           192.168.10.10
end             192.168.10.20
interface       wlan0
opt     dns     8.8.8.8
opt     subnet  255.255.255.0
opt     router  192.168.10.1
EOF

udhcpd /tmp/udhcpd.conf &

ifconfig wlan0 192.168.10.1 netmask 255.255.255.0 up

python3 /stinger/app/bin/wifiserver.py
