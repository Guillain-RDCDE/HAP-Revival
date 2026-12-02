#!/usr/bin/env python3
"""A plain TCP relay: 127.0.0.1:<listen> -> <host>:<port>.

Why it exists: on macOS 15+, Local Network privacy blocks freshly built
command-line binaries (`swift run hap-smoke`) from reaching LAN hosts, while
Apple-signed tools such as /usr/bin/python3 are allowed. Running this with
/usr/bin/python3 lets the smoke test reach a real player during development:

    /usr/bin/python3 apps/ios/Tools/tcp_relay.py 192.168.1.28 60200 --listen 60210
    swift run --package-path apps/ios/HAPKit hap-smoke 127.0.0.1 --port 60210

It forwards bytes only. Connections are handled as they come; HAPKit itself
never opens two at once to the same player.
"""
import argparse
import socket
import threading


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("host")
    p.add_argument("port", type=int)
    p.add_argument("--listen", type=int, default=60210)
    a = p.parse_args()
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", a.listen))
    srv.listen(8)
    print(f"relay 127.0.0.1:{a.listen} -> {a.host}:{a.port}", flush=True)
    while True:
        client, _ = srv.accept()
        upstream = socket.create_connection((a.host, a.port), timeout=600)
        upstream.settimeout(None)
        threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()


if __name__ == "__main__":
    main()
