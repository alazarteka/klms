"""Runs the real klms, with its TLS, against stand-ins for both KAIST servers. Linux only.

usage: python3 -I blood/emulator/tls_check.py BINARY

Everything happens in a private network namespace that has no way out, so nothing can reach KAIST.
There klms.kaist.ac.kr and sso.kaist.ac.kr are this computer, and the only trusted certificate
authority is one made for the run.
"""

import fcntl
import json
import os
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

KLMS, SSO = "klms.kaist.ac.kr", "sso.kaist.ac.kr"
HERE = Path(__file__).resolve().parent


def sh(*command, **more):
    return subprocess.run(command, check=True, capture_output=True, text=True, **more).stdout


class Authority:
    def __init__(self, folder, name):
        self.folder, self.name = folder, name
        sh("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "30",
           "-subj", f"/CN={name}", "-keyout", folder / f"{name}.key", "-out", folder / f"{name}.pem",
           "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign")
        self.pem = folder / f"{name}.pem"

    def issue(self, host, days="30", **versions):
        """A server context that proves it is `host`."""
        at = self.folder / f"{self.name}-{host}-{days}"
        sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={host}", "-keyout", f"{at}.key", "-out", f"{at}.csr")
        Path(f"{at}.ext").write_text(f"subjectAltName=DNS:{host}\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n")
        past = ["-not_before", "20200101000000Z", "-not_after", "20200201000000Z"]
        when = ["-days", days] if days != "expired" else past
        if days == "expired":  # `x509 -req` cannot backdate; `ca` can
            (self.folder / "index").write_text("")
            (self.folder / "ca.cnf").write_text(
                f"[ca]\ndefault_ca=d\n[d]\ndatabase={self.folder}/index\nnew_certs_dir={self.folder}\nserial={self.folder}/serial\n"
                "default_md=sha256\npolicy=p\n[p]\ncommonName=supplied\n")
            (self.folder / "serial").write_text("1000\n")
            sh("openssl", "ca", "-batch", "-notext", "-config", self.folder / "ca.cnf", "-cert", self.pem,
               "-keyfile", self.folder / f"{self.name}.key", "-in", f"{at}.csr", "-out", f"{at}.pem",
               "-startdate", past[1], "-enddate", past[3], "-extfile", f"{at}.ext")
        else:
            sh("openssl", "x509", "-req", "-in", f"{at}.csr", "-CA", self.pem, "-CAkey", self.folder / f"{self.name}.key",
               *when, "-extfile", f"{at}.ext", "-out", f"{at}.pem")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(f"{at}.pem", f"{at}.key")
        for name, value in versions.items():
            setattr(context, name, value)
        return context


def pump(source, sink):
    try:
        while data := source.recv(65536):
            sink.sendall(data)
    except OSError:
        pass
    for end in (source, sink):
        try:
            end.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Front:
    """Speaks TLS on port 443 for both hosts, and is a proxy on port 3128."""

    def __init__(self, contexts, emulator_port):
        self.contexts, self.back = contexts, ("127.0.0.1", emulator_port)
        self.tunnels, self.opened = [], 0
        for host, address in ((KLMS, "127.0.0.2"), (SSO, "127.0.0.3")):
            self.listen(address, 443, lambda c, h=host: self.secure(c, h))
        self.listen("127.0.0.1", 3128, self.proxy)

    def listen(self, address, port, answer):
        listener = socket.create_server((address, port))

        def accept():
            while True:
                threading.Thread(target=answer, args=(listener.accept()[0],), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()

    def secure(self, connection, host):
        try:
            inside = self.contexts[host].wrap_socket(connection, server_side=True)
        except OSError:
            return connection.close()
        first = b""
        try:
            first = inside.recv(65536)  # a client that refuses the certificate sends nothing
        except OSError:
            pass
        if not first:
            return inside.close()
        self.opened += 1
        back = socket.create_connection(self.back)
        back.sendall(first)
        threading.Thread(target=pump, args=(back, inside), daemon=True).start()
        pump(inside, back)

    def proxy(self, connection):
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += connection.recv(1)
        target = head.split()[1].decode()
        self.tunnels.append(target)
        connection.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        self.secure(connection, target.removesuffix(":443"))


def inside(binary):
    with socket.socket() as any_socket:  # bring up "lo": SIOCSIFFLAGS, IFF_UP | IFF_RUNNING
        fcntl.ioctl(any_socket, 0x8914, struct.pack("16sh22x", b"lo", 0x41))
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        trusted, stranger = Authority(folder, "trusted"), Authority(folder, "stranger")
        hosts = folder / "hosts"
        hosts.write_text(f"127.0.0.1 localhost\n127.0.0.2 {KLMS}\n127.0.0.3 {SSO}\n")
        # Seen only in this namespace.
        sh("mount", "--bind", hosts, "/etc/hosts")
        sh("mount", "--bind", trusted.pem, os.path.realpath("/etc/ssl/certs/ca-certificates.crt"))

        server = subprocess.Popen([sys.executable, "-IB", HERE, "0", f"https://{KLMS}", f"https://{SSO}"], stdout=subprocess.PIPE, text=True)
        try:
            origin = server.stdout.readline().strip()
            good = {KLMS: trusted.issue(KLMS), SSO: trusted.issue(SSO)}
            front = Front(dict(good), int(origin.rsplit(":", 1)[1]))
            homes = iter(range(100))

            def klms(home, *args, **env):
                place = folder / f"home{home}"
                place.mkdir(exist_ok=True)
                done = subprocess.run([binary, "--json", "--timeout", "10", *args], capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL,
                                      env={"HOME": str(place), "PATH": "/nowhere", **env})
                return json.loads(done.stdout or done.stderr)

            def remember(home, user):
                config = folder / f"home{home}/.config/klms"
                config.mkdir(parents=True, mode=0o700)
                (config / "login.json").write_text(json.dumps({"version": 1, "username": user, "method": "password", "second_factor": "email", "password_backend": "plaintext-file"}))
                (config / "credentials.json").write_text(json.dumps({"version": 1, "passwords": {user: "correct horse"}}))
                for file in config.iterdir():
                    file.chmod(0o600)

            def log():
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(origin + "/__log") as answer:
                    return json.load(answer)

            for title, env in (("directly", {}), ("through a proxy", {"HTTPS_PROXY": "http://127.0.0.1:3128"})):
                for user in ("direct", "form", "device", "student"):
                    home = next(homes)
                    remember(home, user)
                    log()
                    answer = klms(home, "auth", "login", **env)
                    if user == "student":
                        assert answer["error"]["code"] == "CODE_REQUIRED", answer
                        answer = klms(home, "auth", "login", "--code", "123456", **env)
                    assert answer["ok"], answer
                    for entry in log():
                        if not entry["target"].startswith("/auth/"):
                            assert "sso_session" not in entry["cookies"], f"a sign-in cookie reached KLMS: {entry}"
                        else:
                            assert "MoodleSession" not in entry["cookies"], f"the KLMS session reached the sign-in server: {entry}"
                    courses = klms(home, "courses", "list", **env)
                    assert courses["ok"] and len(courses["data"]) == 6, courses
                    out = folder / f"file{home}"
                    files = klms(home, "files", "list", "--course", "course:101", **env)["data"]
                    saved = klms(home, "files", "download", next(f["ref"] for f in files if f["downloadable"]), "--out", str(out), **env)
                    assert saved["ok"] and out.stat().st_size == saved["data"]["bytes"] > 0, saved
                    print(f"ok: {user} signs in, lists and downloads {title}")
            assert set(front.tunnels) == {f"{KLMS}:443", f"{SSO}:443"}, front.tunnels

            old = {"maximum_version": ssl.TLSVersion.TLSv1_2}
            for title, context in {
                "from an unknown authority": stranger.issue(KLMS),
                "for another host": good[SSO],
                "that expired": trusted.issue(KLMS, "expired"),
                "over TLS 1.2 only": trusted.issue(KLMS, "29", **old),
            }.items():
                front.contexts[KLMS] = context
                front.opened = 0
                for env in ({}, {"HTTPS_PROXY": "http://127.0.0.1:3128"}):
                    answer = klms(0, "courses", "list", **env)
                    assert not answer["ok"] and answer["error"]["code"] == "NETWORK_ERROR", answer
                assert front.opened == 0, f"a request was sent to a server {title}"
                print(f"ok: a certificate {title} is refused, and nothing is sent: {answer['error']['message']}")
        finally:
            server.kill()
            server.wait()


if sys.argv[1] == "--inside":
    inside(sys.argv[2])
else:
    os.execvp("unshare", ["unshare", "--map-root-user", "--mount", "--net", sys.executable, "-IB", __file__, "--inside", os.path.abspath(sys.argv[1])])
