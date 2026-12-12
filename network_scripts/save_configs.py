import requests
import socket
import time

# GNS3 API
API = "http://localhost:3080/v2"


def send_command(sock, command, delay=0.4):
    sock.sendall((command + "\r\n").encode())
    time.sleep(delay)


def read_output(sock):
    data = b""
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    except socket.timeout:
        pass
    return data.decode(errors="ignore")


def save_router(router):
    name = router["name"]
    host = router.get("console_host", "127.0.0.1")
    port = router.get("console")

    if not port:
        print(f"[SKIP] {name}: No console port. Is it started?")
        return

    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.settimeout(1)
            time.sleep(2)

            # Clear initial console output
            read_output(sock)

            send_command(sock, "")
            send_command(sock, "end")        # leave config mode if we are in it
            send_command(sock, "enable")
            read_output(sock)

            send_command(sock, "write memory", delay=3)
            output = read_output(sock)

            # Some IOS images ask "Overwrite the previous NVRAM configuration?[confirm]"
            if "confirm" in output.lower():
                send_command(sock, "", delay=5)
                output += read_output(sock)

            if "[OK]" in output:
                print(f"[DONE] {name}: configuration saved")
            else:
                print(f"[WARN] {name}: no [OK] seen. Check manually with 'show startup-config'")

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

    routers = [n for n in nodes if n["name"] in [f"R{i}" for i in range(1, 10)]]
    routers.sort(key=lambda r: int(r["name"][1:]))
    print(f"Found {len(routers)} routers.")

    for router in routers:
        save_router(router)

    print("\nFinished! Now save the GNS3 project too (Ctrl+S).")


if __name__ == "__main__":
    main()