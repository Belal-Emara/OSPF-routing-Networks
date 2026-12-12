"""Reset the DR/BDR election on the Switch1 segment (R4, R5, R6).

Because the election is non-preemptive, after a failover test R5 stays DR.
This script bounces the Switch1 interface on R4, R5 and R6 at the same time,
so the election runs again from scratch: R4 (200) = DR, R5 (100) = BDR, R6 (1) = DROTHER.
Run it from the same folder as run_tests.py.
"""
import re
import threading
import time

import requests

import run_tests as rt

ROUTERS = ["R4", "R5", "R6"]


def in_parallel(fn):
    threads = [threading.Thread(target=fn, args=(r,)) for r in ROUTERS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def main():
    projects = requests.get(f"{rt.API}/projects").json()
    opened = [p for p in projects if p.get("status") == "opened"]
    if not opened:
        print("No opened GNS3 project found.")
        return

    pid = opened[0]["project_id"]
    nodes = requests.get(f"{rt.API}/projects/{pid}/nodes").json()
    links = requests.get(f"{rt.API}/projects/{pid}/links").json()
    imap = rt.build_iface_map(nodes, links)
    sw = {r: imap.get((r, rt.SWITCH_NAME)) for r in ROUTERS}
    if not all(sw.values()):
        print(f"Switch interfaces not found: {sw}")
        return

    sessions = {}
    try:
        for n in nodes:
            if n["name"] in ROUTERS:
                sessions[n["name"]] = rt.Session(n)

        print("Shutting down the Switch1 interfaces on R4, R5, R6...")
        in_parallel(lambda r: sessions[r].config(f"interface {sw[r]}", "shutdown"))
        time.sleep(5)

        print("Bringing them back up together...")
        in_parallel(lambda r: sessions[r].config(f"interface {sw[r]}", "no shutdown"))

        print("Waiting 60s for the election...")
        time.sleep(60)

        for r in ROUTERS:
            out = sessions[r].run(f"show ip ospf interface {sw[r]}")
            m = re.search(r"State (\w+), Priority (\d+)", out)
            print(f"   {r}: {m.group(1) + ' (priority ' + m.group(2) + ')' if m else 'unknown'}")
    finally:
        for s in sessions.values():
            s.close()


if __name__ == "__main__":
    main()
