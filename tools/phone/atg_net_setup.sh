#!/system/bin/sh
# atg_net_setup.sh — (root) point the client's hardcoded gate at our server
# without frida: resolve the galaxyaura gate domains to localhost via a bind
# mounted hosts file, and REDIRECT the gate ports to the local ssh -R tunnel
# port (127.0.0.1:13103). The game hop uses the IP/port the gate advertises
# (set ATG_ADVERTISE_IP=127.0.0.1 server-side) so it also lands on the tunnel.
set -x

H=/data/local/tmp/hosts.atg
cp -f /system/etc/hosts "$H" 2>/dev/null
if ! grep -q galaxyaura "$H" 2>/dev/null; then
  printf '127.0.0.1 gangsterlogin.galaxyaura.com\n'  >> "$H"
  printf '127.0.0.1 gangsterlogin2.galaxyaura.com\n' >> "$H"
  printf '127.0.0.1 proxy.rlwy.net\n'                >> "$H"
fi
# Asset-download CDN (FileUpdateHelper.mServerUrl default) -> our asset server.
if ! grep -q cdn-doodlemobile "$H" 2>/dev/null; then
  printf '127.0.0.1 liuqinglin.cdn-doodlemobile.com\n' >> "$H"
fi
mount --bind "$H" /system/etc/hosts && echo HOSTS_BOUND || echo HOSTS_BIND_FAIL

for p in 9777 9555 15589 21059; do
  iptables -t nat -C OUTPUT -p tcp --dport $p -j REDIRECT --to-ports 13103 2>/dev/null || \
  iptables -t nat -A OUTPUT -p tcp --dport $p -j REDIRECT --to-ports 13103
done
# http to the CDN (127.0.0.1:80) -> local ssh -R asset tunnel (127.0.0.1:8080).
iptables -t nat -C OUTPUT -p tcp -d 127.0.0.1 --dport 80 -j REDIRECT --to-ports 8080 2>/dev/null || \
iptables -t nat -A OUTPUT -p tcp -d 127.0.0.1 --dport 80 -j REDIRECT --to-ports 8080
echo IPTABLES_DONE

ping -c1 -W1 gangsterlogin.galaxyaura.com 2>&1 | head -2
