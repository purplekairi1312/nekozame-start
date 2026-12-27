#!/usr/bin/env python3
# nekozame-start: the settings service behind the page's settings panel.
#   GET  /config   start.org as JSON
#   POST /config   the changed JSON: start.org is rewritten, kept in git, and the page made again
#   POST /layout   the widgets and the background (layout.json)
#   GET  /pictures                          the photos and background pictures, by folder
#   POST /pictures?folder=F&name=N          a picture (the body) into that folder
#   POST /pictures/remove?folder=F&name=N   out of the folder, into removed/ (nothing is deleted)
#   POST /pictures/rename?folder=F&name=N&to=M
# It only answers the tailnet and this machine, and only pages opened from this machine's own
# name. It does the work by running collect.py, so new code is used without a restart; when
# this file itself changes it ends, and run.sh starts it again within a minute.
# Copyright (C) 2026 purplekairi1312  SPDX-License-Identifier: GPL-3.0-or-later
import http.server
import ipaddress
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(HERE, "data")      # the owner's own things; its own git repository when the owner made it one
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8934
OWN = [ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"),
       ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128")]
try:   # more networks that may change the page, one a line (for example 192.168.1.0/24)
    for line in open(os.path.join(DATA, "networks")):
        if line.strip() and not line.startswith("#"):
            try:
                OWN.append(ipaddress.ip_network(line.strip(), strict=False))
            except ValueError:
                pass
except OSError:
    pass
NAME = socket.gethostname().split(".")[0].lower()
BORN = os.path.getmtime(__file__)


def networks_time():
    try:
        return os.path.getmtime(os.path.join(DATA, "networks"))
    except OSError:
        return 0


NETWORKS = networks_time()
SAVING = threading.Lock()


def own_address(text):
    try:
        ip = ipaddress.ip_address(text.split("%")[0])
        ip = ip.ipv4_mapped or ip if ip.version == 6 else ip
        return any(ip in net for net in OWN if net.version == ip.version)
    except ValueError:
        return False


def own_name(host):
    host = (host or "").lower().strip("[]")
    return host == NAME or host.startswith(NAME + ".") or host == "localhost" or own_address(host)


def git(*args):
    return subprocess.run(["git", "-C", DATA] + list(args), capture_output=True, text=True, timeout=120)


def keep():
    """The change into git, and on to where the repository lives (the next run.sh tries again if that fails)."""
    if not os.path.isdir(os.path.join(DATA, ".git")):
        return
    git("add", "--", *[n for n in ("start.org", "start.md", "start.txt", "layout.json") if os.path.exists(os.path.join(DATA, n))])
    if git("diff", "--cached", "--quiet").returncode:
        git("commit", "-q", "-m", "Changed on the page")
        if git("push", "-q", "origin", "HEAD:main").returncode:
            if git("pull", "-q", "--rebase", "origin", "main").returncode:
                git("rebase", "--abort")
            else:
                git("push", "-q", "origin", "HEAD:main")


FOLDERS = {"photos": "photos", "top/day": "backgrounds/top/day", "top/night": "backgrounds/top/night",
           "bottom/day": "backgrounds/bottom/day", "bottom/night": "backgrounds/bottom/night"}
KINDS = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def safe_name(name):
    """A plain file name of a picture, or None."""
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = "".join(c if c.isalnum() or c in "._-" else "-" for c in name).lstrip(".-")
    return name if name and name.lower().endswith(KINDS) and len(name) <= 120 else None


def pictures():
    out = {}
    for key, folder in FOLDERS.items():
        try:
            out[key] = sorted(n for n in os.listdir(os.path.join(DATA, folder)) if n.lower().endswith(KINDS) and not n.startswith("."))
        except OSError:
            out[key] = []
    return out


def copy_pictures():
    subprocess.run([sys.executable, os.path.join(HERE, "collect.py"), "--pictures"], capture_output=True, timeout=120)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "nekozame-start"

    def log_message(self, *a):
        pass

    def answer(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        origin = self.headers.get("Origin")
        if origin and own_name(urllib.parse.urlsplit(origin).hostname):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        """Only this machine and the tailnet, asked under this machine's name, from its own page."""
        origin = self.headers.get("Origin")
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").startswith("[") else (self.headers.get("Host") or "").split("]")[0]
        return (own_address(self.client_address[0]) and own_name(host)
                and (origin is None or own_name(urllib.parse.urlsplit(origin).hostname)))

    def do_OPTIONS(self):
        self.answer(200 if self.allowed() else 403, {})

    def do_GET(self):
        if self.allowed() and self.path == "/pictures":
            return self.answer(200, {"folders": pictures(), "paths": FOLDERS})
        if not self.allowed() or self.path != "/config":
            return self.answer(403 if not self.allowed() else 404, {"error": "no"})
        r = subprocess.run([sys.executable, os.path.join(HERE, "collect.py"), "--config"], capture_output=True, text=True, timeout=60)
        try:
            self.answer(200, json.loads(r.stdout))
        except ValueError:
            self.answer(500, {"error": "couldn't read the links file"})

    def picture(self, url):
        """Add, remove or rename one picture; the page's copy follows at once."""
        q = urllib.parse.parse_qs(url.query)
        folder, name = FOLDERS.get((q.get("folder") or [""])[0]), safe_name((q.get("name") or [""])[0])
        if not folder or not name or not self.headers.get("Origin"):
            return self.answer(400, {"error": "Not a picture"})
        path = os.path.join(DATA, folder, name)
        with SAVING:
            if url.path == "/pictures":
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    size = 0
                if not 0 < size <= 30 * 1024 * 1024:
                    return self.answer(400, {"error": "Too big (30 MB at most)"})
                data = self.rfile.read(size)
                if not data.startswith((b"\xff\xd8", b"\x89PNG", b"GIF8", b"RIFF")):
                    return self.answer(400, {"error": "Not a picture"})
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".part", "wb") as f:    # whole or not at all
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(path + ".part", path)
            elif not os.path.isfile(path):
                return self.answer(404, {"error": "Not found"})
            elif url.path == "/pictures/remove":
                gone = os.path.join(DATA, "removed", folder)
                os.makedirs(gone, exist_ok=True)
                os.replace(path, os.path.join(gone, time.strftime("%Y%m%d-%H%M%S-") + name))
            else:
                to = safe_name((q.get("to") or [""])[0])
                if not to or os.path.exists(os.path.join(DATA, folder, to)):
                    return self.answer(400, {"error": "Name taken"})
                os.replace(path, os.path.join(DATA, folder, to))
            copy_pictures()
        self.answer(200, {"ok": True, "folders": pictures()})

    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        if self.allowed() and url.path in ("/pictures", "/pictures/remove", "/pictures/rename"):
            return self.picture(url)
        if self.allowed() and url.path == "/layout" and self.headers.get("Origin"):
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = 0
            if not 0 < size < 600000:
                return self.answer(400, {"error": "Too big"})
            body = self.rfile.read(size)
            with SAVING:
                r = subprocess.run([sys.executable, os.path.join(HERE, "collect.py"), "--layout"], input=body, capture_output=True, timeout=180)
            if r.returncode:
                return self.answer(400, {"error": (r.stdout.decode("utf-8", "replace").strip() or "Not saved")[:300]})
            threading.Thread(target=keep, daemon=True).start()
            return self.answer(200, {"ok": True})
        if not self.allowed() or self.path != "/config":
            return self.answer(403 if not self.allowed() else 404, {"error": "no"})
        if not self.headers.get("Origin") or "json" not in (self.headers.get("Content-Type") or ""):
            return self.answer(403, {"error": "no"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if not 0 < size < 300000:
            return self.answer(400, {"error": "too big"})
        body = self.rfile.read(size)
        with SAVING:
            r = subprocess.run([sys.executable, os.path.join(HERE, "collect.py"), "--save"], input=body, capture_output=True, timeout=180)
            if r.returncode:
                return self.answer(400, {"error": (r.stdout.decode("utf-8", "replace").strip() or "not saved")[:300]})
            threading.Thread(target=keep, daemon=True).start()
        self.answer(200, {"ok": True})


class Server(http.server.ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)   # both kinds of address, where the system allows it
        except OSError:
            pass
        super().server_bind()


def newer_code():
    while True:
        time.sleep(30)
        try:
            if os.path.getmtime(__file__) != BORN or networks_time() != NETWORKS:
                os._exit(0)
        except OSError:
            pass


def main():
    servers = []
    for family, where in ((socket.AF_INET6, "::"), (socket.AF_INET, "0.0.0.0")):
        try:
            if family == socket.AF_INET:
                s = http.server.ThreadingHTTPServer((where, PORT), Handler)
                s.daemon_threads = True
            else:
                s = Server((where, PORT), Handler)
            servers.append(s)
        except OSError:
            pass   # taken: another copy runs (or the first socket already covers both kinds)
    if not servers:
        return
    threading.Thread(target=newer_code, daemon=True).start()
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
