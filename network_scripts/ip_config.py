import requests
import socket
import time

# GNS3 API
API = "http://localhost:3080/v2"

# Interfaces that may be used for the LAN (first free one is picked)
LAN_CANDIDATES = [
    "FastEthernet0/0",
    "FastEthernet1/0",
    "FastEthernet1/1",
    "FastEthernet2/0",
    "FastEthernet2/1",
    "FastEthernet3/0",
    "FastEthernet3/1",
]

MASK30 = "255.255.255.252"
MASK29 = "255.255.255.248"
MASK24 = "255.255.255.0"

# Point-to-point links: (routerA, routerB): (ipA, ipB)   -> /30
P2P = {
    ("R7", "R9"): ("10.0.79.1", "10.0.79.2"),
    ("R7", "R8"): ("10.0.78.1", "10.0.78.2"),
    ("R8", "R9"): ("10.0.89.1", "10.0.89.2"),
    ("R7", "R1"): ("10.0.17.1", "10.0.17.2"),
    ("R1", "R2"): ("10.1.12.1", "10.1.12.2"),
    ("R1", "R3"): ("10.1.13.1", "10.1.13.2"),
    ("R2", "R3"): ("10.1.23.1", "10.1.23.2"),
    ("R8", "R4"): ("10.0.48.1", "10.0.48.2"),
    ("R4", "R5"): ("10.2.45.1", "10.2.45.2"),
    ("R4", "R6"): ("10.2.46.1", "10.2.46.2"),
    ("R5", "R6"): ("10.2.56.1", "10.2.56.2"),
}

# Switch1 segment 10.2.100.0/29
SWITCH_NAME = "Switch1"
SWITCH_IPS = {
    "R4": "10.2.100.1",
    "R5": "10.2.100.2",
    "R6": "10.2.100.3",
}

# Build a lookup: (router, neighbor) -> (ip, mask)
LINK_IP = {}
for (a, b), (ip_a, ip_b) in P2P.items():
    LINK_IP[(a, b)] = (ip_a, MASK30)
    LINK_IP[(b, a)] = (ip_b, MASK30)
for r, ip in SWITCH_IPS.items():
    LINK_IP[(r, SWITCH_NAME)] = (ip, MASK29)


def send_command(sock, command, delay=0.4):
    sock.sendall((command + "\r\n").encode())
    time.sleep(delay)


def build_plan(routers, nodes, links):
    """Return {router_name: [(interface, ip, mask, description), ...]}"""
    id_to_name = {n["node_id"]: n["name"] for n in nodes}
    router_names = {r["name"] for r in routers}
    plan = {name: [] for name in router_names}
    used = {name: set() for name in router_names}

    for link in links:
        ends = link.get("nodes", [])
        if len(ends) != 2:
            continue
        for me, other in ((ends[0], ends[1]), (ends[1], ends[0])):
            me_name = id_to_name.get(me["node_id"])
            other_name = id_to_name.get(other["node_id"])
            if me_name not in router_names:
                continue
            iface = f"FastEthernet{me['adapter_number']}/{me['port_number']}"
            used[me_name].add(iface)
            key = (me_name, other_name)
            if key not in LINK_IP:
                print(f"[WARN] {me_name}: no IP defined for link to {other_name} ({iface})")
                continue
            ip, mask = LINK_IP[key]
            plan[me_name].append((iface, ip, mask, f"to {other_name}"))

    # LAN on the first free interface
    for name in router_names:
        n = int(name[1:])
        free = [i for i in LAN_CANDIDATES if i not in used[name]]
        if not free:
            print(f"[WARN] {name}: no free interface for LAN")
            continue
        plan[name].append((free[0], f"192.168.{n}.1", MASK24, "LAN"))

    return plan


def configure_router(router, entries):
    name = router["name"]
    host = router.get("console_host", "127.0.0.1")
    port = router.get("console")
    n = int(name[1:])

    if not port:
        print(f"[SKIP] {name}: No console port. Is it started?")
        return

    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.settimeout(1)
            time.sleep(2)

            try:
                sock.recv(4096)
            except socket.timeout:
                pass

            send_command(sock, "")
            send_command(sock, "no")          # skip initial config dialog if shown
            send_command(sock, "")
            send_command(sock, "enable")
            send_command(sock, "configure terminal")
            send_command(sock, f"hostname {name}")

            # Loopback = router ID
            send_command(sock, "interface Loopback0")
            send_command(sock, f"ip address {n}.{n}.{n}.{n} 255.255.255.255")
            send_command(sock, "exit")

            for iface, ip, mask, desc in entries:
                send_command(sock, f"interface {iface}")
                send_command(sock, f"description {desc}")
                send_command(sock, f"ip address {ip} {mask}")
                send_command(sock, "no shutdown")
                send_command(sock, "exit")
                print(f"   {name}: {iface:<16} {ip:<15} {mask}  ({desc})")

            send_command(sock, "end")
            send_command(sock, "show ip interface brief", delay=1)

            print(f"[DONE] {name}: IPs configured")

    except Exception as e:
        print(f"[ERROR] {name}: {e}")


def main():
    projects = requests.get(f"{API}/projects").json()
    opened = [p for p in projects if p.get("status") == "opened"]

    if not opened:
        print("No opened GNS3 project found.")
        return

    project = opened[0]
    project_id = project["project_id"]
    print(f"Project: {project['name']}")

    nodes = requests.get(f"{API}/projects/{project_id}/nodes").json()
    links = requests.get(f"{API}/projects/{project_id}/links").json()

    routers = [n for n in nodes if n["name"] in [f"R{i}" for i in range(1, 10)]]
    routers.sort(key=lambda r: int(r["name"][1:]))
    print(f"Found {len(routers)} routers.")

    plan = build_plan(routers, nodes, links)

    for router in routers:
        configure_router(router, plan[router["name"]])

    print("\nFinished!")


if __name__ == "__main__":
    main()