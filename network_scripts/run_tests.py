import re
import socket
import sys
import time

import requests

# GNS3 API
API = "http://localhost:3080/v2"
OUT_FILE = "ospf_test_results.txt"

ROUTERS = [f"R{i}" for i in range(1, 10)]
SWITCH_NAME = "Switch1"

# Required outputs (taken from every router)
SHOW_COMMANDS = [
    "show ip ospf neighbor",
    "show ip route ospf",
    "show ip ospf interface brief",
    "show ip protocols",
    "show ip ospf database",
]

# Failure tests: (title, router, peer, source LAN ip, destination LAN ip)
LINK_TESTS = [
    ("Area 1 failure: link R1-R3", "R1", "R3", "192.168.1.1", "192.168.3.1"),
    ("Area 0 failure: link R7-R8", "R7", "R8", "192.168.7.1", "192.168.5.1"),
]


def log(text=""):
    with open(OUT_FILE, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def section(title):
    line = "=" * 70
    log(f"\n{line}\n{title}\n{line}")
    print(f"\n>> {title}")


class Session:
    def __init__(self, router):
        self.name = router["name"]
        host = router.get("console_host") or "127.0.0.1"
        self.sock = socket.create_connection((host, router["console"]), timeout=5)
        self.sock.settimeout(0.5)
        self.prompt = re.compile(rf"{self.name}(\(config[^)]*\))?#\s*$")

        time.sleep(1)
        self._drain(1)
        self.sock.sendall(b"\r\n")
        self._drain(1)
        self.sock.sendall(b"end\r\n")
        out = self._drain(1.5)
        if out.rstrip().endswith(">"):
            self.sock.sendall(b"enable\r\n")
            self._drain(1.5)
        self.run("terminal length 0", timeout=5)
        self.run("terminal width 512", timeout=5)

    def _drain(self, seconds):
        data = ""
        end = time.time() + seconds
        while time.time() < end:
            try:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                data += chunk.decode(errors="ignore")
            except socket.timeout:
                pass
        return data

    def run(self, cmd, timeout=30):
        # Flush leftovers (syslog messages such as %OSPF-5-ADJCHG) before sending,
        # so they are not mistaken for the output of this command.
        self._drain(1.0)
        self.sock.sendall((cmd + "\r\n").encode())
        data = ""
        end = time.time() + timeout
        while time.time() < end:
            try:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                data += chunk.decode(errors="ignore")
            except socket.timeout:
                pass
            # Only accept a prompt that appears AFTER the echoed command
            pos = data.find(cmd)
            if pos >= 0 and self.prompt.search(data[pos + len(cmd):]):
                break
        return data.replace("\r", "")

    def config(self, *cmds):
        self.run("configure terminal", timeout=5)
        for c in cmds:
            self.run(c, timeout=5)
        self.run("end", timeout=5)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def build_iface_map(nodes, links):
    """(router, peer_name) -> interface name, read from the GNS3 links."""
    id_to_name = {n["node_id"]: n["name"] for n in nodes}
    result = {}
    for link in links:
        ends = link.get("nodes", [])
        if len(ends) != 2:
            continue
        for me, other in ((ends[0], ends[1]), (ends[1], ends[0])):
            a = id_to_name.get(me["node_id"])
            b = id_to_name.get(other["node_id"])
            if a in ROUTERS:
                result[(a, b)] = f"FastEthernet{me['adapter_number']}/{me['port_number']}"
    return result


def trace(sess, src, dst):
    return sess.run(
        f"traceroute {dst} source {src} numeric probe 1 timeout 1 ttl 1 10",
        timeout=40,
    )


# --------------------------------------------------------------------- tests

def test_show_commands(sessions):
    for name in ROUTERS:
        section(f"{name}: required show commands")
        for cmd in SHOW_COMMANDS:
            log(f"\n--- {name}# {cmd}")
            log(sessions[name].run(cmd, timeout=20))
        print(f"   {name} done")


def test_ping_matrix(sessions):
    section("LAN to LAN ping matrix (each router pings every other LAN)")
    matrix = {}
    for src in ROUTERS:
        sn = int(src[1:])
        for dst in ROUTERS:
            if dst == src:
                continue
            dn = int(dst[1:])
            out = sessions[src].run(
                f"ping 192.168.{dn}.1 source 192.168.{sn}.1", timeout=30
            )
            m = re.search(r"Success rate is (\d+) percent", out)
            matrix[(src, dst)] = int(m.group(1)) if m else -1
            log(f"\n--- {src}# ping 192.168.{dn}.1 source 192.168.{sn}.1")
            log(out)
        print(f"   {src} done")

    header = "from\\to " + " ".join(f"{d:>5}" for d in ROUTERS)
    log("\nSummary (success rate %, '-' = same router, 'ERR' = no result):")
    log(header)
    failed = 0
    for src in ROUTERS:
        cells = []
        for dst in ROUTERS:
            if src == dst:
                cells.append("    -")
            else:
                v = matrix[(src, dst)]
                if v != 100:
                    failed += 1
                cells.append(" ERR " if v == -1 else f"{v:>5}")
        log(f"{src:<8}" + " ".join(cells))
    msg = "ALL 72 LAN pairs reachable" if failed == 0 else f"{failed} pair(s) NOT fully reachable"
    log("\n" + msg)
    print("   " + msg)


def test_traceroutes(sessions):
    section("Traceroute between areas")
    pairs = [("R2", 2, 6), ("R1", 1, 9), ("R3", 3, 4)]
    for r, s, d in pairs:
        log(f"\n--- {r}# traceroute 192.168.{d}.1 source 192.168.{s}.1")
        log(trace(sessions[r], f"192.168.{s}.1", f"192.168.{d}.1"))


def test_link_failure(sessions, imap, title, r, peer, src, dst):
    section(title)
    iface = imap.get((r, peer))
    if not iface:
        log(f"Could not find the interface of {r} toward {peer}. Skipped.")
        return
    s = sessions[r]
    log(f"Tested interface: {r} {iface}")

    log(f"\n--- BEFORE: {r}# traceroute {dst} source {src}")
    log(trace(s, src, dst))
    log(f"--- BEFORE: {r}# show ip route {dst}")
    log(s.run(f"show ip route {dst}"))

    try:
        s.config(f"interface {iface}", "shutdown")
        print(f"   {r} {iface} shut down, waiting 15s...")
        time.sleep(15)

        log(f"\n--- AFTER FAILURE: {r}# show ip ospf neighbor")
        log(s.run("show ip ospf neighbor"))
        log(f"--- AFTER FAILURE: {r}# traceroute {dst} source {src}")
        log(trace(s, src, dst))
        log(f"--- AFTER FAILURE: {r}# show ip route {dst}")
        log(s.run(f"show ip route {dst}"))
    finally:
        s.config(f"interface {iface}", "no shutdown")
        print(f"   {r} {iface} restored, waiting 20s...")
        time.sleep(20)

    log(f"\n--- RESTORED: {r}# traceroute {dst} source {src}")
    log(trace(s, src, dst))


def test_dr_failover(sessions, imap):
    section("Area 2 DR failover (Switch1 segment)")
    sw = {r: imap.get((r, SWITCH_NAME)) for r in ("R4", "R5", "R6")}
    if not all(sw.values()):
        log(f"Switch interfaces not found: {sw}. Skipped.")
        return

    def state(label):
        for r in ("R4", "R5", "R6"):
            log(f"\n--- {label}: {r}# show ip ospf interface {sw[r]}")
            out = sessions[r].run(f"show ip ospf interface {sw[r]}")
            m = re.search(r"State (\w+), Priority (\d+)", out)
            log(out)
            if m:
                print(f"   {label}: {r} is {m.group(1)} (priority {m.group(2)})")

    state("BEFORE")
    log("\n--- BEFORE: R6# show ip ospf neighbor")
    log(sessions["R6"].run("show ip ospf neighbor"))

    try:
        sessions["R4"].config(f"interface {sw['R4']}", "shutdown")
        print("   R4 Switch interface shut down, waiting 50s (dead timer)...")
        time.sleep(50)
        state("AFTER R4 FAILURE")
        log("\n--- AFTER R4 FAILURE: R6# show ip ospf neighbor")
        log(sessions["R6"].run("show ip ospf neighbor"))
    finally:
        sessions["R4"].config(f"interface {sw['R4']}", "no shutdown")
        print("   R4 Switch interface restored, waiting 50s...")
        time.sleep(50)

    state("AFTER R4 RETURNS (non-preemptive)")
    log("\n--- AFTER R4 RETURNS: R6# show ip ospf neighbor")
    log(sessions["R6"].run("show ip ospf neighbor"))


# ---------------------------------------------------------------------- main

def main():
    run_failure = "--failure" in sys.argv

    projects = requests.get(f"{API}/projects").json()
    opened = [p for p in projects if p.get("status") == "opened"]
    if not opened:
        print("No opened GNS3 project found.")
        return

    pid = opened[0]["project_id"]
    print(f"Project: {opened[0]['name']}")
    nodes = requests.get(f"{API}/projects/{pid}/nodes").json()
    links = requests.get(f"{API}/projects/{pid}/links").json()
    imap = build_iface_map(nodes, links)

    open(OUT_FILE, "w", encoding="utf-8").close()
    log(f"OSPF test results - {time.strftime('%Y-%m-%d %H:%M:%S')}")

    sessions = {}
    try:
        for n in nodes:
            if n["name"] in ROUTERS:
                if not n.get("console"):
                    print(f"[SKIP] {n['name']}: no console port. Is it started?")
                    continue
                try:
                    sessions[n["name"]] = Session(n)
                    print(f"[OK] connected to {n['name']}")
                except Exception as e:
                    print(f"[ERROR] {n['name']}: {e}")

        if len(sessions) != len(ROUTERS):
            print("Not all routers are reachable. Close other consoles / start the routers and try again.")
            return

        test_show_commands(sessions)
        test_ping_matrix(sessions)
        test_traceroutes(sessions)

        if run_failure:
            for title, r, peer, src, dst in LINK_TESTS:
                test_link_failure(sessions, imap, title, r, peer, src, dst)
            test_dr_failover(sessions, imap)
        else:
            print("\n(Failure tests skipped. Run with --failure to include them.)")

    finally:
        for s in sessions.values():
            s.close()

    print(f"\nFinished! Results saved in: {OUT_FILE}")


if __name__ == "__main__":
    main()