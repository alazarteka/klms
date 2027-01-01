"""Checks that a klms binary reaches KLMS through an HTTP proxy, with a stand-in proxy.

usage: python3 -I blood/emulator/proxy_check.py BINARY

Nothing leaves this computer: the stand-in answers the CONNECT itself and then hangs up, so the
request fails right after the tunnel opens. What is checked is what the proxy was asked.
"""

import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

SITE = "https://klms.kaist.ac.kr"


def serve(listener, answer, seen):
    connection, _ = listener.accept()
    with connection:
        head = b""
        while not head.endswith(b"\r\n\r\n") and (data := connection.recv(4096)):
            head += data
        seen.append(head.decode())
        connection.sendall(answer)
        connection.settimeout(2)
        try:
            seen.append(connection.recv(4096))
        except OSError:
            seen.append(b"")


def ask(binary, answer, setting, **more):
    """(what the proxy saw, the failure klms printed)"""
    with socket.create_server(("127.0.0.1", 0)) as listener, tempfile.TemporaryDirectory() as home:
        session = {"version": 1, "origin": SITE + ":443", "created_at": 1, "cookies": [{"name": "MoodleSession", "value": "s"}], "devices": []}
        place = Path(home, "klms")
        place.mkdir(mode=0o700)
        Path(place, "session.json").write_text(json.dumps(session))
        os.chmod(place / "session.json", 0o600)
        seen = []
        thread = threading.Thread(target=serve, args=(listener, answer, seen), daemon=True)
        thread.start()
        port = listener.getsockname()[1]
        env = {"HOME": home, "XDG_STATE_HOME": home, "HTTPS_PROXY": setting.format(port=port), **more}
        done = subprocess.run([binary, "--json", "--timeout", "5", "--base-url", SITE, "courses", "list"], env=env, capture_output=True, timeout=30)
        if seen or not more:
            thread.join(5)
        return seen, json.loads(done.stderr)["error"]


def main():
    binary = os.path.abspath(sys.argv[1])
    connect = "CONNECT klms.kaist.ac.kr:443 HTTP/1.1\r\nHost: klms.kaist.ac.kr:443\r\n"

    seen, error = ask(binary, b"HTTP/1.1 200 Connection established\r\n\r\n", "http://127.0.0.1:{port}")
    assert seen[0] == connect + "\r\n", seen
    assert error["code"] == "NETWORK_ERROR" and "proxy" not in error["message"], error
    assert b"MoodleSession" not in seen[1], "the session reached the proxy"

    seen, error = ask(binary, b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n", "http://me:p%40w@127.0.0.1:{port}")
    login = base64.b64encode(b"me:p@w").decode()
    assert seen[0] == f"{connect}Proxy-Authorization: Basic {login}\r\n\r\n", seen
    assert "proxy refused the connection (HTTP 407)" in error["message"], error
    assert "p@w" not in json.dumps(error) and "p%40w" not in json.dumps(error), error

    print("ok: tunnel request, proxy login, refusal")


main()
