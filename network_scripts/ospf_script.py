import requests
import socket
import time
import ipaddress

# GNS3 API
API = "http://localhost:3080/v2"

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

# (routerA, routerB): (ipA, ipB, area)
P2P = {
    ("R7", "R9"): ("10.0.79.1", "10.0.79.2", 0),
    ("R7", "R8"): ("10.0.78.1", "10.0.78.2", 0),
    ("R8", "R9"): ("10.0.89.1", "10.0.89.2", 0),
    ("R7", "R1"): ("10.0.17.1", "10.0.17.2", 1),
    ("R1", "R2"): ("10.1.12.1", "10.1.12.2", 1),
    ("R1", "R3"): ("10.1.13.1", "10.1.13.2", 1),
    ("R2", "R3"): ("10.1.23.1", "10.1.23.2", 1),
    ("R8", "R4"): ("10.0.48.1", "10.0.48.2", 2),
    ("R4", "R5"): ("10.2.45.1", "10.2.45.2", 2),
    ("R4", "R6"): ("10.2.46.1", "10.2.46.2", 2),
    ("R5", "R6"): ("10.2.56.1", "10.2.56.2", 2),
}

SWITCH_NAME = "Switch1"
SWITCH_AREA = 2
SWITCH_IPS = {"R4": "10.2.100.1", "R5": "10.2.100.2", "R6": "10.2.100.3"}

# DR / BDR / DROther priorities on the Switch1 segment
SWITCH_PRIORITY = {"R4": 200, "R5": 100, "R6": 1}

# Area of each router's own LAN + loopback
ROUTER_AREA = {
    "R1": 1, "R2": 1, "R3": 1,
    "R4": 2, "R5": 2, "R6": 2,
    "R7": 0, "R8": 0, "R9": 0,
}

# (router, neighbor) -> (ip, mask, area)
LINK_IP = {}
for (a, b), (ip_a, ip_b, area) in P2P.items():
    LINK_IP[(a, b)] = (ip_a, MASK30, area)
    LINK_IP[(b, a)] = (ip_b, MASK30, area)
for r, ip in SWITCH_IPS.items():
    LINK_IP[(r, SWITCH_NAME)] = (ip, MASK29, SWITCH_AREA)


def send_command(sock, command, delay=0.4):
    sock.sendall((command + "\r\n").encode())
    time.sleep(delay)


def net_wild(ip, mask):
    net = ipaddress.ip_interface(f"{ip}/{mask}").network
    return str(net.network_address), str(net.hostmask)


def build_plan(routers, nodes, links):
    """Return {router: {"links": [...], "lan": iface}}"""
    id_to_name = {n["node_id"]: n["name"] for n in nodes}
    names = {r["name"] for r in routers}
    plan = {n: {"links": [], "lan": None} for n in names}
    used = {n: set() for n in names}

    for link in links:
        ends = link.get("nodes", [])
        if len(ends) != 2:
            continue
        for me, other in ((ends[0], ends[1]), (ends[1], ends[0])):
            me_name = id_to_name.get(me["node_id"])
            other_name = id_to_name.get(other["node_id"])
            if me_name not in names:
                continue
            iface = f"FastEthernet{me['adapter_number']}/{me['port_number']}"
            used[me_name].add(iface)
            key = (me_name, other_name)
            if key not in LINK_IP:
                print(f"[WARN] {me_name}: no plan for link to {other_name} ({iface})")
                continue
            ip, mask, area = LINK_IP[key]
            plan[me_name]["links"].append(
                {"iface": iface, "ip": ip, "mask": mask, "area": area, "peer": other_name}
            )

    for n in names:
        free = [i for i in LAN_CANDIDATES if i not in used[n]]
        plan[n]["lan"] = free[0] if free else None
    return plan


def configure_router(router, info):
    name = router["name"]
    host = router.get("console_host", "127.0.0.1")
    port = router.get("console")
    n = int(name[1:])
    area = ROUTER_AREA[name]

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
            send_command(sock, "enable")
            send_command(sock, "configure terminal")

            for l in info["links"]:
                if l["peer"] == SWITCH_NAME:
                    # DR/BDR priority on the Switch1 segment (stays broadcast)
                    if name in SWITCH_PRIORITY:
                        send_command(sock, f"interface {l['iface']}")
                        send_command(sock, f"ip ospf priority {SWITCH_PRIORITY[name]}")
                        send_command(sock, "exit")
                        print(f"   {name}: {l['iface']} priority {SWITCH_PRIORITY[name]}")
                else:
                    # Direct router-to-router links: point-to-point (no DR/BDR election)
                    send_command(sock, f"interface {l['iface']}")
                    send_command(sock, "ip ospf network point-to-point")
                    send_command(sock, "exit")
                    print(f"   {name}: {l['iface']} point-to-point (to {l['peer']})")

            # OSPF process
            send_command(sock, "router ospf 1")
            send_command(sock, f"router-id {n}.{n}.{n}.{n}")
            send_command(sock, "auto-cost reference-bandwidth 1000")

            # Loopback
            send_command(sock, f"network {n}.{n}.{n}.{n} 0.0.0.0 area {area}")

            # LAN
            send_command(sock, f"network 192.168.{n}.0 0.0.0.255 area {area}")
            if info["lan"]:
                send_command(sock, f"passive-interface {info['lan']}")

            # WAN links
            seen = set()
            for l in info["links"]:
                network, wildcard = net_wild(l["ip"], l["mask"])
                if (network, wildcard) in seen:
                    continue
                seen.add((network, wildcard))
                send_command(sock, f"network {network} {wildcard} area {l['area']}")

            send_command(sock, "end")

            # Force a fresh DR/BDR election on the Switch1 segment
            if name in SWITCH_PRIORITY:
                send_command(sock, "clear ip ospf process")
                send_command(sock, "yes", delay=1)

            send_command(sock, "show ip ospf interface brief", delay=1)
            print(f"[DONE] {name}: OSPF configured (area {area}, router-id {n}.{n}.{n}.{n})")

    except Exception as e:
        print(f"[ERROR] {name}: {e}")


def main():
    projects = requests.get(f"{API}/projects").json()
    opened = [p for p in projects if p.get("status") == "opened"]
    if not opened:
        print("No opened GNS3 project found.")
        return

    project = opened[0]
    pid = project["project_id"]
    print(f"Project: {project['name']}")

    nodes = requests.get(f"{API}/projects/{pid}/nodes").json()
    links = requests.get(f"{API}/projects/{pid}/links").json()

    routers = [x for x in nodes if x["name"] in [f"R{i}" for i in range(1, 10)]]
    routers.sort(key=lambda r: int(r["name"][1:]))
    print(f"Found {len(routers)} routers.")

    plan = build_plan(routers, nodes, links)

    for router in routers:
        configure_router(router, plan[router["name"]])

    print("\nFinished! Wait ~40 seconds, then run: show ip ospf neighbor")


if __name__ == "__main__":
    main()