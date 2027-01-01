"""Runs the same cases with two klms binaries against the emulator and reports differences.

usage: python3 -I blood/emulator/compare.py REFERENCE CANDIDATE [-k TEXT] [--cases FILE...] [-v]

A case (cases/*.json holds a list of them):
  name      unique label
  session   false to start signed out (default: a saved MoodleSession=fixture-session)
  files     {path relative to the fresh home: text}, written before the first step
  control   emulator paths fetched before the first step, e.g. "/__sso/omit-key"
  base_url  replaces the --base-url value; "{origin}" is the emulator
  steps     [{"args": [...], "stdin": "...", "tty": true}]; "{out}" in args is a fresh
            directory, "tty" makes stdin a terminal nothing is typed into, and "typed"
            lists what is typed there, each line once the program asks for it

Both binaries run one after the other with the same emulator port and the same
directory paths, so neither needs normalizing.
"""

import argparse
import datetime
import fcntl
import hashlib
import itertools
import json
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import termios
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
EMULATOR = HERE
STEP_TIMEOUT = 60
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---- normalization: everything that is allowed to differ is listed here ----
#
# 1. Times within a day of the run, as epoch s/ms/us/ns or ISO 8601 date-times: equal
#    if they are the same instant (fixture data) or lie the same distance from the
#    start of their own run, give or take CLOCK_SLACK seconds (the binary's clock).
# 2. Request body lengths are dropped from the server log.
# 3. SQLite files are compared as SQL dumps; their -wal/-shm/-journal files are skipped.

TIME = re.compile(  # ISO 8601 date-time, or a bare epoch number
    r"(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)|(?<![\w.])(\d{10,19})(?![\w.])"
)
SIDECARS = ("-wal", "-shm", "-journal")
CLOCK_SLACK = 30
MARK = re.compile("\0(-?\\d+)/(-?\\d+)\0")  # a time: \0 instant / distance from run start \0


def age(seconds, start):
    return f"\0{seconds:.0f}/{seconds - start:.0f}\0" if abs(seconds - start) < 86400 else None


def epoch_age(number, start):
    return next((a for scale in (1, 1e3, 1e6, 1e9) if (a := age(number / scale, start))), None)


def iso_age(text, start):
    try:
        when = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    return age(when.timestamp(), start)


def normalize(value, start):
    if isinstance(value, dict):
        return {normalize(k, start): normalize(v, start) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v, start) for v in value]
    if isinstance(value, str):
        return TIME.sub(lambda m: (iso_age(m[1], start) if m[1] else epoch_age(int(m[2]), start)) or m[0], value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return epoch_age(value, start) or value
    return value


def same(a, b):
    if not (isinstance(a, str) and isinstance(b, str)):
        return canonical(a) == canonical(b)
    return MARK.sub("\0", a) == MARK.sub("\0", b) and all(
        x[0] == y[0] or abs(int(x[1]) - int(y[1])) <= CLOCK_SLACK
        for x, y in zip(MARK.findall(a), MARK.findall(b))
    )


# ---- running one binary ----


def start_emulator(port):
    server = subprocess.Popen(
        [sys.executable, "-I", "-B", str(EMULATOR), str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    origin = server.stdout.readline().strip()
    if not origin:
        server.wait()
        raise RuntimeError(f"the emulator did not start on port {port}")
    return server, origin


def fetch(url):
    with OPENER.open(url, timeout=10) as response:
        return json.load(response)


def write(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def seed(case, home, origin, start):
    if case.get("session", True):
        scheme_host, port = origin.rsplit(":", 1)
        session = {
            "version": 1,
            "origin": f"{scheme_host}:{port}",
            "created_at": int(start),
            "cookies": [{"name": "MoodleSession", "value": "fixture-session"}],
            "devices": [],
        }
        write(home / "state/klms/session.json", json.dumps(session, indent=2))
    for name, text in case.get("files", {}).items():
        write(home / name, text)


def run_step(binary, step, base_url, root):
    home = root / "home"
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_STATE_HOME": str(home / "state"),
        "XDG_DATA_HOME": str(home / "data"),
        "PATH": str(root / "bin"),
        "TZ": "UTC",
        "LANG": "C.UTF-8",
    }
    args = [a.replace("{out}", str(root / "out")) for a in step["args"]]
    command = [binary, "--base-url", base_url, *args]
    options = dict(env=env, cwd=root, capture_output=True, timeout=STEP_TIMEOUT, start_new_session=True)
    if "typed" in step:
        return run_typed(command, step["typed"], env, root)
    if step.get("tty"):
        master, slave = os.openpty()
        try:
            done = subprocess.run(command, stdin=slave, **options)
        finally:
            os.close(master)
            os.close(slave)
    else:
        done = subprocess.run(command, input=step.get("stdin", "").encode(), **options)
    return done.returncode, done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")


QUESTION = re.compile(rb"(KAIST ID or email|KAIST password|Six-digit code sent by [^\n:]+): \Z")


def run_typed(command, lines, env, root):
    """Answers each question with the next line. What the terminal shows joins stderr, because a
    program may ask on either, and is compared as a set of phrases: the two arrive in any order.
    The echo of a typed KAIST ID is left out, as the terminal may close before it is read. Any other
    echo stays: a password must never show."""
    master, slave = os.openpty()
    child = subprocess.Popen(
        command, env=env, cwd=root, stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
    )
    os.close(slave)
    out, shown, waiting = b"", {master: b"", child.stderr.fileno(): b""}, list(lines)
    echoed = set()
    deadline = time.time() + STEP_TIMEOUT
    sources = {child.stdout.fileno(), child.stderr.fileno(), master}
    try:
        while sources:
            ready, _, _ = select.select(sources, [], [], max(0, deadline - time.time()))
            if not ready:
                child.kill()
                raise subprocess.TimeoutExpired(command, STEP_TIMEOUT)
            for source in ready:
                try:
                    data = os.read(source, 65536)
                except OSError:  # the terminal's other side is gone
                    data = b""
                if not data:
                    sources.discard(source)
                elif source == child.stdout.fileno():
                    out += data
                else:
                    shown[source] += data
                    question = QUESTION.search(shown[source])
                    if question and waiting:
                        # A hidden question drops whatever was typed before echo went off.
                        time.sleep(0.2)
                        if question[1] == b"KAIST ID or email":
                            echoed.add(waiting[0])
                        os.write(master, waiting.pop(0).encode() + b"\n")
        code = child.wait()
    finally:
        os.close(master)
        child.stdout.close()
        child.stderr.close()
    phrases = [p for text in shown.values() for p in re.split(r"(?<=: )|\r?\n", text.decode(errors="replace"))]
    phrases = sorted(p for p in phrases if p and p not in echoed)
    return code, out.decode(errors="replace"), "\n".join(phrases)


def sqlite_dump(path):
    with tempfile.TemporaryDirectory() as scratch:
        for suffix in ("", *SIDECARS):
            source = Path(f"{path}{suffix}")
            if source.exists():
                shutil.copy(source, Path(scratch) / f"db{suffix}")
        database = sqlite3.connect(Path(scratch) / "db")
        try:
            return list(database.iterdump())
        finally:
            database.close()


def content(path):
    data = path.read_bytes()
    if data.startswith(b"SQLite format 3\0"):
        return sqlite_dump(path)
    try:
        text = data.decode()
    except UnicodeDecodeError:
        return f"binary sha256 {hashlib.sha256(data).hexdigest()}"
    try:
        return json.loads(text)
    except ValueError:
        return text


def snapshot(root):
    """{relative path: "mode content"} of everything the binary may have written."""
    files = {}
    for path in sorted(root.rglob("*")):
        name = str(path.relative_to(root))
        if name.endswith(SIDECARS):
            continue
        mode = f"{path.lstat().st_mode & 0o777:o}"
        if path.is_symlink():
            files[name] = {"link": os.readlink(path)}
        elif path.is_dir():
            files[name + "/"] = {"mode": mode}
        else:
            files[name] = {"mode": mode, "content": content(path)}
    return files


def parsed(text, is_json):
    if is_json:
        try:
            return json.loads(text)
        except ValueError:
            pass
    return text


def observe(binary, case, root, port):
    """One dict per step, plus the port the emulator used."""
    shutil.rmtree(root, ignore_errors=True)
    for name in ("home", "out", "bin"):
        (root / name).mkdir(parents=True)
    server, origin = start_emulator(port)
    try:
        start = time.time()
        seed(case, root / "home", origin, start)
        for path in case.get("control", []):
            fetch(origin + path)
        fetch(origin + "/__log")
        base_url = case.get("base_url", "{origin}").replace("{origin}", origin)
        steps = []
        for step in case["steps"]:
            try:
                code, stdout, stderr = run_step(binary, step, base_url, root)
            except subprocess.TimeoutExpired:
                code, stdout, stderr = "timeout", "", ""
            is_json = "--json" in step["args"]
            log = fetch(origin + "/__log")
            for entry in log:
                del entry["body_length"]
            seen = {
                "exit": code,
                "stdout": parsed(stdout, is_json),
                "stderr": parsed(stderr, is_json),
                "requests": log,
                "files": snapshot(root),
            }
            steps.append(normalize(seen, start))
        return steps, int(origin.rsplit(":", 1)[1])
    finally:
        server.kill()
        server.wait()


# ---- comparing ----


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def differences(reference, candidate, at=""):
    """[(path, reference value, candidate value)] for every differing leaf; for a list, its first differing item."""
    if isinstance(reference, dict) and isinstance(candidate, dict):
        return [
            d
            for key in sorted(reference.keys() | candidate.keys())
            for d in differences(reference.get(key, "<absent>"), candidate.get(key, "<absent>"), f"{at}.{key}")
        ]
    if isinstance(reference, list) and isinstance(candidate, list):
        pairs = enumerate(itertools.zip_longest(reference, candidate, fillvalue="<end>"))
        return next((d for i, (a, b) in pairs if (d := differences(a, b, f"{at}[{i}]"))), [])
    return [] if same(reference, candidate) else [(at, reference, candidate)]


def shown(value):
    return re.sub(r"\\u0000-?\d+/(-?\d+)\\u0000", r"<now\1s>", canonical(value))


def clip(value, around):
    text = shown(value)
    begin = max(0, around - 30)
    return ("…" if begin else "") + text[begin : begin + 90] + ("…" if len(text) > begin + 90 else "")


def describe(path, a, b):
    same = len(os.path.commonprefix([shown(a), shown(b)]))
    return f"{path}: {clip(a, same)} != {clip(b, same)}"


def compare(binaries, case, verbose):
    root = Path(tempfile.mkdtemp(prefix="klms-cmp-"))
    try:
        reference, port = observe(binaries[0], case, root, 0)
        candidate, _ = observe(binaries[1], case, root, port)
    except Exception as error:
        return f"FAIL {case['name']}: harness error: {error!r}"
    finally:
        shutil.rmtree(root, ignore_errors=True)
    found = [
        d
        for number, (a, b) in enumerate(zip(reference, candidate), 1)
        for d in differences(a, b, f"step{number}")
    ]
    if not found:
        return None
    line = f"FAIL {case['name']}: " + "; ".join(describe(*d) for d in found[:3])
    if len(found) > 3:
        line += f"; +{len(found) - 3} more"
    if verbose:
        line += "".join(f"\n  {path}\n    ref  {shown(a)}\n    cand {shown(b)}" for path, a, b in found)
    return line


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("reference")
    parser.add_argument("candidate")
    parser.add_argument("-k", default="", help="only cases whose name contains this")
    parser.add_argument("--cases", nargs="+", type=Path, default=sorted((HERE / "cases").glob("*.json")))
    parser.add_argument("-v", action="store_true", help="show every difference in full")
    options = parser.parse_args()
    if sys.platform == "darwin":
        sys.exit("refusing to run on macOS: `auth forget` would purge the real keychain")
    binaries = [shutil.which(b) or sys.exit(f"not an executable: {b}") for b in (options.reference, options.candidate)]
    binaries = [os.path.abspath(b) for b in binaries]
    cases = [c for file in options.cases for c in json.loads(file.read_text()) if options.k in c["name"]]
    if not cases:
        sys.exit("no cases selected")
    with ThreadPoolExecutor(8) as pool:
        failures = [line for line in pool.map(lambda c: compare(binaries, c, options.v), cases) if line]
    for line in failures:
        print(line)
    print(f"{len(cases)} cases, {len(cases) - len(failures)} same, {len(failures)} differ")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
