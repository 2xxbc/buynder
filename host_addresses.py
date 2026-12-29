"""This machine's own addresses, read from the system when a service starts.

After a power cut the router may hand the server a new LAN address. Reading the addresses at startup
(instead of typing them into code or .env) means the dev site, the API's CORS/cookie rule and the ops
board keep working on the new address after the next restart. Used by app.py and ops_dashboard/.
"""
import ipaddress
import socket
import subprocess

TAILSCALE = ipaddress.ip_network("100.64.0.0/10")              # Tailscale's (CGNAT) address range
SKIP_PREFIXES = ("docker", "br-", "veth", "virbr", "lxc")       # container bridges aren't "the LAN"


def own_interfaces():
    """Every non-loopback IPv4 address with its network, e.g. a LAN address/24 and a Tailscale address/32."""
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():                # "2: eth0    inet 192.168.1.50/24 brd ... scope global ..."
        parts = line.split()
        if len(parts) < 4 or parts[2] != "inet" or parts[1].startswith(SKIP_PREFIXES):
            continue
        try:
            iface = ipaddress.ip_interface(parts[3])
        except ValueError:
            continue
        if not iface.ip.is_loopback:
            found.append(iface)
    return found


def mdns_name():
    """<hostname>.local, the name the LAN can always find this machine by (e.g. myserver.local)."""
    host = socket.gethostname().split(".")[0].strip().lower()
    return f"{host}.local" if host else None


def own_hostnames():
    """The LAN and Tailscale addresses this machine has right now, plus <hostname>.local."""
    names = {str(i.ip) for i in own_interfaces() if i.ip.is_private or i.ip in TAILSCALE}
    if mdns_name():
        names.add(mdns_name())
    return names


def own_lan_networks():
    """The private LAN subnet(s) this machine is on, e.g. 192.168.1.0/24 (not Tailscale's single address)."""
    return {i.network for i in own_interfaces()
            if i.ip.is_private and i.ip not in TAILSCALE and i.network.prefixlen < 32}
