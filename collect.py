#!/usr/bin/env python3
# nekozame-start: a start page. Reads data/start.org, checks what it lists
# and writes public/index.html. Meant to run from cron every minute.
#   collect.py            check everything and write the page
#   collect.py --config   print start.org as JSON (for the settings on the page)
#   collect.py --save     read that JSON from stdin, write start.org, then the page
# Copyright (C) 2026 purplekairi1312  SPDX-License-Identifier: GPL-3.0-or-later
import random
import concurrent.futures as cf
import fcntl
import hashlib
import html
import html.parser
import json
import os
import re
import shlex
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(HERE, "data")      # the owner's own things: links, layout, passwords, pictures. Never part of this repository.
CONF, MD = "", False


def find_conf():
    """The links file: Org (start.org) or Markdown (start.md, start.txt), whichever is there."""
    global CONF, MD
    CONF = next((p for p in (os.path.join(DATA, n) for n in ("start.org", "start.md", "start.txt")) if os.path.exists(p)),
                os.path.join(DATA, "start.md"))
    MD = not CONF.endswith(".org")


find_conf()
OUT = os.path.join(HERE, "public")

# what each kind of box holds, in the order the parts are written in start.org
SEARCH = "https://duckduckgo.com/?q=%s"   # where Search goes; "#+search:" in start.org changes it
KINDS = {
    "services": ("name", "url", "note", "check", "widget", "icon"),
    "bookmarks": ("name", "url", "note", "icon"),
    "machines": ("name", "address", "note", "ssh"),
    "disks": ("name", "place"),
    "backups": ("name", "place", "limit", "note"),
    "reminders": ("name",),
}

# Runs here for local paths and, through ssh, on the other machines.
FACTS = r'''
import json, os, re, subprocess, sys

def newest(path, depth=2, limit=20000):
    try:
        best = os.stat(path).st_mtime
    except OSError:
        return None
    seen, todo = 0, [(path, 0)]
    while todo:
        p, d = todo.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    seen += 1
                    if seen > limit:
                        return best
                    try:
                        best = max(best, e.stat(follow_symlinks=False).st_mtime)
                        if d + 1 < depth and e.is_dir(follow_symlinks=False):
                            todo.append((e.path, d + 1))
                    except OSError:
                        pass
        except OSError:
            pass
    return best

def mounts():
    """Every real disk that is mounted: its device, where, how full, and its label and model where the system tells."""
    try:
        lines = subprocess.run(["df", "-kP"], capture_output=True, text=True, timeout=15).stdout.splitlines()[1:]
    except (OSError, subprocess.SubprocessError):
        return None
    names = {}
    try:
        rows = json.loads(subprocess.run(["lsblk", "-J", "-l", "-o", "KNAME,PATH,LABEL,MODEL,PKNAME"], capture_output=True, text=True, timeout=10).stdout)["blockdevices"]
        by = {r["kname"]: r for r in rows}
        for r in rows:     # a partition or volume has no model of its own: its disk's
            up, model = r, ""
            for _ in range(8):
                model = (up.get("model") or "").strip()
                if model or not up.get("pkname") or up["pkname"] not in by:
                    break
                up = by[up["pkname"]]
            names[r["path"]] = {"label": (r.get("label") or "").strip(), "model": model, "disk": "/dev/" + up["kname"]}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:    # OpenBSD: the boot messages name each disk
        for m in re.finditer(r"^((?:sd|wd|nvme)\d+) at .*?<([^>]*)>", open("/var/run/dmesg.boot").read(), re.M):
            parts = [p.strip() for p in m.group(2).split(",")]
            names["bsd:" + m.group(1)] = " ".join(p for p in parts[:2] if p and p != "ATA")
    except OSError:
        pass
    out, seen = [], set()
    for line in lines:
        f = line.split()
        if len(f) < 6 or not f[0].startswith("/dev/") or f[0].startswith(("/dev/loop", "/dev/vnd")) or f[0] in seen:
            continue
        at = " ".join(f[5:])
        try:
            total, used, free = int(f[1]) * 1024, int(f[2]) * 1024, int(f[3]) * 1024
        except ValueError:
            continue
        if total < 2 * 1024 ** 3 or at.startswith(("/boot", "/snap", "/var/lib/docker", "/var/lib/containers", "/System/Volumes")):
            continue
        seen.add(f[0])
        n = names.get(os.path.realpath(f[0])) or names.get(f[0]) or {}
        disk, model = n.get("disk", f[0]), n.get("model", "")
        bsd = re.match(r"/dev/((?:sd|wd|nvme)\d+)[a-p]$", f[0])
        if bsd and not n:
            disk, model = "/dev/" + bsd.group(1), names.get("bsd:" + bsd.group(1), "")
        out.append({"device": f[0], "at": at, "total": total, "used": used, "free": free, "label": n.get("label", ""), "model": model, "disk": disk})
    return out

def facts(req):
    out = {"disks": {}, "backups": {}, "containers": None, "mem": None, "sys": None, "mounts": None}
    if req.get("mounts"):
        out["mounts"] = mounts()
    for p in req.get("disks", []):
        try:
            s = os.statvfs(p)
            out["disks"][p] = {"total": s.f_blocks * s.f_frsize, "free": s.f_bavail * s.f_frsize,
                               "used": (s.f_blocks - s.f_bfree) * s.f_frsize}
        except OSError:
            out["disks"][p] = None
    for p in req.get("backups", []):
        out["backups"][p] = newest(p)
    if req.get("containers"):
        names = set()
        for tool in ("docker", "podman"):
            try:
                r = subprocess.run([tool, "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=10)
                if r.returncode == 0:
                    names.update(r.stdout.split())
            except (OSError, subprocess.SubprocessError):
                pass
        out["containers"] = sorted(names)
    try:
        m = dict(l.split(":", 1) for l in open("/proc/meminfo"))
        kb = lambda k: int(m[k].split()[0]) * 1024
        out["mem"] = {"total": kb("MemTotal"), "free": kb("MemAvailable")}
    except (OSError, KeyError, ValueError):
        pass
    try:
        cpu = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        out["sys"] = {"load": [float(x) for x in open("/proc/loadavg").read().split()[:3]], "cpus": os.cpu_count() or 1,
                      "uptime": float(open("/proc/uptime").read().split()[0]), "busy": sum(cpu) - cpu[3] - cpu[4], "all": sum(cpu)}
    except (OSError, ValueError, IndexError):
        try:    # no /proc (OpenBSD, macOS): the load, and the uptime from the boot time
            import time
            boot = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
            sec = re.search(r"sec = (\d+)", boot)
            out["sys"] = {"load": list(os.getloadavg()), "cpus": os.cpu_count() or 1,
                          "uptime": time.time() - int(sec.group(1) if sec else boot.strip())}
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            pass
    return out
'''
exec(FACTS)


# ---- start.org -------------------------------------------------------------

def read_org(path):
    """start.org as {"settings": {...}, "groups": [{"name", "kind", "items": [{...}]}]}."""
    settings, groups, group = {}, [], None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip()
        if MD:      # "# title", "key: value" before the first group, "## group"
            m = re.match(r"#\s+(.*)", line)
            if m:
                settings["title"] = m.group(1).strip()
                continue
            m = re.match(r"(\w+):\s+(.*)", line) if group is None else None
        else:
            m = re.match(r"#\+(\w+):\s*(.*)", line)
        if m:
            settings[m.group(1).lower()] = m.group(2).strip()
            continue
        m = re.match(r"##+\s+(.*?)\s*((?::\w+)+:)?$" if MD else r"\*+\s+(.*?)\s*((?::\w+)+:)?$", line)
        if m:
            tags = (m.group(2) or "").strip(":").split(":")
            kind = next((k for k in KINDS if k in tags), "bookmarks" if "nocheck" in tags else "services")
            group = {"name": m.group(1), "kind": kind, "items": []}
            groups.append(group)
            continue
        m = re.match(r"\s*[-+]\s+(.*)", line)
        if m and group is not None:
            group["items"].append(read_item(group["kind"], [p.strip() for p in m.group(1).split(" :: ")]))
    return {"settings": settings, "groups": groups}


def read_item(kind, parts):
    item = dict.fromkeys(KINDS[kind], "")
    if kind in ("services", "bookmarks"):
        m = re.match(r"\[\[([^\]]+)\]\[([^\]]+)\]\]", parts[0])      # Org: [[address][name]]
        md = re.match(r"\[([^\]]+)\]\((.+)\)$", parts[0])               # Markdown: [name](address)
        item["url"], item["name"] = (m.group(1), m.group(2)) if m else (md.group(2), md.group(1)) if md else (parts[0], parts[0])
        for p in parts[1:]:
            word = p.split(" ", 1)[0]
            if word in KINDS[kind] and word in ("check", "widget", "icon") and " " in p:
                item[word] = p.split(" ", 1)[1].strip()
            elif not item["note"]:
                item["note"] = p
    else:
        for key, p in zip(KINDS[kind], parts):
            item[key] = p
    return item


def write_org(model):
    note = ["The start page is made from this file. Change it here or in the Links widget's settings on the page;",
            "the page rewrites this file when you save there. README.md explains the format."]
    if MD:
        out = ["# %s" % model["settings"].get("title", "start"), ""]
        out += ["%s: %s" % (k, v) for k, v in sorted(model["settings"].items()) if k != "title" and v]
        out += ["", "<!-- " + note[0], "     " + note[1] + " -->", ""]
    else:
        out = ["#+title: %s" % model["settings"].get("title", "start")]
        out += ["#+%s: %s" % (k, v) for k, v in sorted(model["settings"].items()) if k != "title" and v]
        out += [""] + ["# " + n for n in note] + [""]
    for g in model["groups"]:
        out.append("%s %s%s" % ("##" if MD else "*", g["name"], "" if g["kind"] == "services" else " :%s:" % g["kind"]))
        for it in g["items"]:
            if g["kind"] in ("services", "bookmarks"):
                parts = ["[%s](%s)" % (it["name"], it["url"]) if MD else "[[%s][%s]]" % (it["url"], it["name"])]
                if it.get("note"):
                    parts.append(it["note"])
                for word in ("check", "widget", "icon"):
                    if it.get(word):
                        parts.append("%s %s" % (word, it[word]))
            else:
                parts = [it.get(k, "") for k in KINDS[g["kind"]]]
                while len(parts) > 1 and not parts[-1]:
                    parts.pop()
            out.append("- " + " :: ".join(parts))
        out.append("")
    return "\n".join(out)


def clean(model):
    """What came from the page's settings, checked: only known kinds and fields, plain one-line text."""
    def text(v, most=300):
        v = re.sub(r"\s+", " ", str(v if v is not None else "")).strip()
        v = v.replace(" :: ", " : ").replace("[[", "[").replace("]]", "]")
        return v[:most]
    had = model.get("settings") or {}
    good = {"settings": {"title": text(had.get("title") or "start", 60)}, "groups": []}
    if re.match(r"#[0-9a-fA-F]{6}$", text(had.get("accent"))):
        good["settings"]["accent"] = text(had.get("accent")).lower()
    if text(had.get("search")):
        if not re.match(r"https?://[^\s\"'()<>]+$", text(had.get("search"))) or "%s" not in text(had.get("search")):
            raise ValueError("Search URL: an address with %s where the words go")
        good["settings"]["search"] = text(had.get("search"))
    if text(had.get("background")):
        if not re.match(r"https?://[^\s\"'()<>]+$", text(had.get("background"))):
            raise ValueError("the background must be the address of a picture (http:// or https://)")
        good["settings"]["background"] = text(had.get("background"))
    for g in (model.get("groups") or [])[:40]:
        kind = g.get("kind") if g.get("kind") in KINDS else "services"
        name = text(g.get("name"), 60).lstrip("*#- ") or kind
        name = re.sub(r"\s+(:\w+)+:$", "", name)
        group = {"name": name, "kind": kind, "items": []}
        for it in (g.get("items") or [])[:200]:
            item = {k: text(it.get(k)) for k in KINDS[kind]}
            item["name"] = item["name"].lstrip("*#-+ ").replace("]", ")").replace("[", "(")
            if kind in ("services", "bookmarks"):
                if not re.match(r"https?://[^\s\]\[]+$", item["url"]):
                    raise ValueError('"%s": the address must start with http:// or https://' % (item["name"] or item["url"]))
                item["name"] = item["name"] or urllib.parse.urlsplit(item["url"]).hostname or item["url"]
                if item["icon"] and not re.match(r"https?://[^\s\]\[]+$", item["icon"]):
                    raise ValueError('"%s": the icon must be the address of a picture (http:// or https://)' % item["name"])
            if not item["name"]:
                continue
            group["items"].append(item)
        good["groups"].append(group)
    return good


def place(text):
    """"server:/mnt/disk" -> ("server", "/mnt/disk"); "/data" -> ("", "/data")."""
    m = re.match(r"([\w.@-]+):(/.*)", text)
    return (m.group(1), m.group(2)) if m else ("", text)


def hours(text):
    m = re.match(r"(\d+)\s*([dh])", text or "")
    return int(m.group(1)) * (24 if m.group(2) == "d" else 1) if m else None


# ---- checks ----------------------------------------------------------------

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def loose_tls():
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE   # own machines use self-signed certificates
    return ctx


def http_state(url):
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=loose_tls()))
    try:
        opener.open(urllib.request.Request(url, headers={"User-Agent": "nekozame-start"}), timeout=6).close()
        return "up"
    except urllib.error.HTTPError as e:   # a login page or a redirect still means it runs
        return "up" if e.code < 500 else "error %d" % e.code
    except Exception:
        return "down"


def tcp_state(target):
    host, _, port = target.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout=4).close()
        return "up"
    except (OSError, ValueError):
        return "down"


def ping(ip):
    # how long to wait for the answer: every system spells it differently
    wait = {"linux": ["-W", "2"], "darwin": ["-t", "2"]}.get(sys.platform, ["-w", "2"])
    try:
        return subprocess.run(["ping", "-c", "1"] + wait + [ip], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def get_json(url):
    with urllib.request.urlopen(url, timeout=6) as r:
        return json.load(r)


def qbittorrent(base):
    base = base.rstrip("/")
    try:
        info = get_json(base + "/api/v2/transfer/info")
        going = get_json(base + "/api/v2/torrents/info?filter=downloading")
    except Exception:
        return None
    going = [t for t in going if not str(t.get("state", "")).lower().startswith(("stopped", "paused"))]
    going.sort(key=lambda t: -t.get("dlspeed", 0))
    return {"kind": "qbittorrent", "down": info.get("dl_info_speed", 0), "up": info.get("up_info_speed", 0), "active": len(going),
            "torrents": [{"name": str(t.get("name", "?")), "done": float(t.get("progress", 0)), "size": t.get("size", 0),
                          "eta": t.get("eta", 0)} for t in going[:6]]}


def varint(n):
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def read_varint(f):
    n = 0
    for i in range(5):
        c = f.read(1)
        if not c:
            raise EOFError
        n |= (c[0] & 0x7F) << (7 * i)
        if not c[0] & 0x80:
            return n
    raise ValueError


def minecraft(target):
    """The server list ping: who is playing."""
    host, _, port = target.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=4) as s:
            s.settimeout(6)
            h = host.encode()
            hello = b"\x00" + varint(760) + varint(len(h)) + h + struct.pack(">H", int(port)) + b"\x01"
            s.sendall(varint(len(hello)) + hello + b"\x01\x00")
            f = s.makefile("rb")
            read_varint(f), read_varint(f)
            data = f.read(read_varint(f))
        d = json.loads(data)
        p = d.get("players", {})
        words = d.get("description", "")
        if isinstance(words, dict):
            words = str(words.get("text", "")) + "".join(str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in words.get("extra", []))
        words = re.sub("\u00a7.", "", str(words)).strip().splitlines()
        return {"kind": "minecraft", "motd": words[0].strip()[:60] if words else "", "online": int(p.get("online", 0)), "max": int(p.get("max", 0)),
                "names": [str(x.get("name", "?")) for x in p.get("sample", [])], "version": str((d.get("version") or {}).get("name", ""))}
    except Exception:
        return None


def widget(item):
    kind, _, arg = item["widget"].partition(" ")
    if kind == "qbittorrent":
        return qbittorrent(arg.strip() or (item["check"] if item["check"].startswith("http") else item["url"]))
    if kind == "minecraft" and arg.strip():
        return minecraft(arg.strip())
    return None


def remote_facts(host, req):
    if not host:
        return facts(req)
    code = FACTS + "\nprint(json.dumps(facts(json.loads(%r))))\n" % json.dumps(req)
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", host, "python3", "-"],
                           input=code, capture_output=True, text=True, timeout=40)
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


# ---- icons: each page's own icon, fetched here and kept for a week ------------

def icon_for(url, known, now, own=""):
    key = hashlib.sha1((url + " " + own).encode()).hexdigest()[:16]
    had = known.get(key)
    if had and now - had["at"] < (7 * 86400 if had["file"] else 3600) and (not had["file"] or os.path.exists(os.path.join(OUT, "icons", had["file"]))):
        return key, had
    got = {"file": "", "at": now}
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=loose_tls()))
    def fetch(u, most, agent="startpage/1.0"):
        # a plain name first: sites that test browsers for bots (Anubis) let it through; a browser's name is the second try
        try:
            with opener.open(urllib.request.Request(u, headers={"User-Agent": agent}), timeout=8) as r:
                return r.read(most), r.geturl()
        except Exception:
            host = urllib.parse.urlsplit(u).hostname or ""
            if host.endswith(".ts.net"):     # a Tailscale name this machine can't look up: go by the machine's short name
                ip = socket.gethostbyname(host.split(".")[0])
                port = urllib.parse.urlsplit(u).port or (443 if u.startswith("https") else 80)
                r = subprocess.run(["curl", "-skL", "-m", "8", "--max-filesize", str(most), "--resolve", "%s:%d:%s" % (host, port, ip), u], capture_output=True, timeout=12)
                if r.returncode == 0 and r.stdout:
                    return r.stdout[:most], u
            if agent == "startpage/1.0":
                return fetch(u, most, "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0")
            raise
    try:
        choices = [(9, own)] if own else []
        try:
            if own:
                raise LookupError   # a picture you chose yourself: nothing to look for
            page, final = fetch(url, 400000)
            for tag in re.findall(rb"<link\b[^>]*>", page, re.I):
                rel = re.search(rb'rel=["\']?([^"\'>]+)', tag, re.I)
                href = re.search(rb'href=["\']?([^"\'\s>]+)', tag, re.I)
                if rel and href and b"icon" in rel.group(1).lower() and b"mask" not in rel.group(1).lower():
                    h = html.unescape(href.group(1).decode("utf-8", "replace"))
                    # the page's own icon before the phone one (that one has a filled background); the biggest of them
                    side = re.search(rb'sizes=["\']?(\d+)', tag, re.I)
                    best = 4 if h.lower().split("?")[0].endswith(".svg") else 1 if b"apple" in rel.group(1).lower() else 2 + min(int(side.group(1)) if side else 0, 999) / 1000
                    choices.append((best, urllib.parse.urljoin(final, h)))
        except Exception:
            final = url
        choices.sort(key=lambda c: -c[0])
        for _, u in choices + ([] if own else [(0, urllib.parse.urljoin(final, "/favicon.ico"))]):
            try:
                data, _ = fetch(u, 600000)
                if data.lstrip()[:5].lower() in (b"<!doc", b"<html"):     # a page, not a picture: ask as a browser
                    data, _ = fetch(u, 600000, "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0")
            except Exception:
                continue
            ext = ("png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "ico" if data[:4] == b"\x00\x00\x01\x00" else
                   "gif" if data[:3] == b"GIF" else "jpg" if data[:2] == b"\xff\xd8" else
                   "webp" if data[8:12] == b"WEBP" else "svg" if b"<svg" in data[:2000].lower() else "")
            if ext and len(data) < 600000:
                os.makedirs(os.path.join(OUT, "icons"), exist_ok=True)
                write_whole(os.path.join(OUT, "icons", key + "." + ext), data)
                got["file"] = key + "." + ext
                break
    except Exception:
        pass
    if not got["file"] and had and had["file"]:
        return key, had   # keep the old picture when the page can't be reached today
    return key, got


# ---- gathering ---------------------------------------------------------------

def gather(model, now):
    want = {}   # machine -> what to ask it
    def ask(host):
        return want.setdefault(host, {"disks": [], "backups": [], "containers": False, "mounts": False})

    try:
        known = json.load(open(os.path.join(OUT, "icons", "index.json")))
    except (OSError, ValueError):
        known = {}
    pool = cf.ThreadPoolExecutor(max_workers=24)
    states, widgets, icons, found = {}, {}, {}, {}
    seen_machines = any(g["kind"] == "machines" for g in model["groups"])
    covered = set()   # game servers a service already shows
    for g in model["groups"]:
        for it in g["items"] if g["kind"] == "services" else []:
            if it["widget"].startswith("minecraft "):
                covered.add(it["widget"][10:].strip().lower())
    names = {}
    for g in model["groups"]:
        for it in g["items"] if g["kind"] == "machines" else []:
            if it["address"]:
                names[it["address"]] = it["name"]
    # a Minecraft server on its usual port on any of the machines shows by itself
    for address, name in names.items():
        if not {"%s:25565" % name.lower(), "%s:25565" % address} & covered:
            found[pool.submit(minecraft, "%s:25565" % address)] = name
    for g in model["groups"]:
        for it in g["items"]:
            if g["kind"] in ("services", "bookmarks"):
                icons[pool.submit(icon_for, it["url"], known, now, it["icon"])] = it
            if g["kind"] == "services":
                check = it["check"] or it["url"]
                if check == "none":
                    it["state"] = None
                elif check.startswith("container "):
                    host, _, cname = check[10:].strip().rpartition(":")
                    ask(host)["containers"] = True
                    it["container"] = (host, cname)
                elif check.startswith("tcp "):
                    states[pool.submit(tcp_state, check[4:].strip())] = it
                else:
                    states[pool.submit(http_state, check)] = it
                if it["widget"]:
                    widgets[pool.submit(widget, it)] = it
            elif g["kind"] == "machines":
                if it["address"]:
                    states[pool.submit(lambda ip: "up" if ping(ip) else "down", it["address"])] = it
                if it["ssh"]:
                    ask(it["ssh"])["mounts"] = True
                    seen_machines = True
            elif g["kind"] in ("disks", "backups") and it["place"]:
                host, path = place(it["place"])
                ask(host)[g["kind"]].append(path)
    if seen_machines:
        ask("")["mounts"] = True     # this machine is always one of them
    answers = {h: pool.submit(remote_facts, h, req) for h, req in want.items()}

    for job, it in states.items():
        it["state"] = job.result()
    for job, it in widgets.items():
        it["stats"] = job.result()
    model["found"] = [{"machine": name, "stats": job.result()} for job, name in found.items() if job.result()]
    fresh = {}
    for job, it in icons.items():
        key, got = job.result()
        fresh[key] = got
        it["picture"] = got["file"]
    answers = {h: j.result() for h, j in answers.items()}
    pool.shutdown()
    if fresh != known:
        os.makedirs(os.path.join(OUT, "icons"), exist_ok=True)
        write_whole(os.path.join(OUT, "icons", "index.json"), json.dumps(fresh))
        for name in os.listdir(os.path.join(OUT, "icons")):   # pictures of links that are gone
            if name != "index.json" and name.split(".")[0] not in fresh:
                os.remove(os.path.join(OUT, "icons", name))

    for g in model["groups"]:
        for it in g["items"]:
            if "container" in it:
                host, cname = it.pop("container")
                names = (answers.get(host) or {}).get("containers")
                it["state"] = None if names is None else ("up" if cname in names else "down")
            if g["kind"] in ("disks", "backups") and it["place"]:
                host, path = place(it["place"])
                it["value"] = ((answers.get(host) or {}).get(g["kind"]) or {}).get(path)
    return {h: {"mem": a.get("mem"), "sys": a.get("sys"), "mounts": a.get("mounts")} for h, a in answers.items() if a}


# ---- the page ----------------------------------------------------------------

E = html.escape


def size(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1000 or unit == "TiB":
            return ("%.0f %s" if n >= 10 or unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024


def ago(seconds):
    if seconds < 5400:
        return "%d min ago" % max(1, seconds // 60)
    if seconds < 2 * 86400:
        return "%d h ago" % round(seconds / 3600)
    return "%d days ago" % round(seconds / 86400)


def eta(seconds):
    if not seconds or seconds >= 8640000:
        return ""
    if seconds < 5400:
        return "%d min" % max(1, seconds // 60)
    if seconds < 2 * 86400:
        return "%d h" % round(seconds / 3600)
    return "%d d" % round(seconds / 86400)


def meter(frac, bad=False):
    return '<span class="m"><i%s style="width:%.0f%%"></i></span>' % (' class="bad"' if bad else "", 100 * max(0, min(1, frac)))


def picture(it, cls="ic"):
    if it.get("picture"):
        return '<img class="%s" src="icons/%s" alt="">' % (cls, E(it["picture"]))
    return '<i class="%s l">%s</i>' % (cls, E((it["name"][:1] or "?")))


def bars(points, top=None, cls="", width=0):
    """A bar for each kept measure, the newest on the right; empty places first while the history is short."""
    top = top or max(points or [0]) or 1
    cells = ["<i style=\"height:0\"></i>"] * max(0, width - len(points)) + [
        '<i style="height:%.0f%%"></i>' % max(1, min(100, 100 * p / top)) for p in points]
    return '<div class="hist %s">%s</div>' % (cls, "".join(cells))


def box(title, body, right=""):
    return '<section class="box"><h3>%s<span>%s</span></h3>%s</section>' % (E(title), E(right), body)


def table(head, rows):
    """head: names; '>' in front = numbers on the right, 'w:' = the wide column, 's:' = a narrow one."""
    def cell(tag, h, text):
        cls = " ".join(c for c, mark in (("n", ">"), ("w", "w:"), ("s", "s:")) if mark in h[:3])
        return "<%s%s>%s</%s>" % (tag, ' class="%s"' % cls if cls else "", text, tag)
    name = lambda h: E(h.replace(">", "").replace("w:", "").replace("s:", ""))
    out = "<table><tr>%s</tr>" % "".join(cell("th", h, name(h)) for h in head)
    for r in rows:
        out += "<tr>%s</tr>" % "".join(cell("td", head[i], c) for i, c in enumerate(r))
    return out + "</table>"


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def long_span(seconds):
    if seconds < 5400:
        return plural(max(1, round(seconds / 60)), "minute")
    if seconds < 2 * 86400:
        return plural(round(seconds / 3600), "hour")
    return plural(round(seconds / 86400), "day")


def span_of(seconds):
    if seconds < 5400:
        return "%d min" % max(1, round(seconds / 60))
    if seconds < 2 * 86400:
        return "%d h" % round(seconds / 3600)
    return "%d days" % round(seconds / 86400)


LAYOUT = os.path.join(DATA, "layout.json")
POSITIONS = ("topLeft", "topCentre", "topRight", "middleLeft", "middleCentre", "middleRight", "bottomLeft", "bottomCentre", "bottomRight")
WIDGETS = ("time", "greeting", "search", "links", "photo", "message", "notes", "todo", "torrents", "tailscale", "weather", "quote", "contributions", "minecraft")


def default_layout():
    return {"background": {"blur": 0, "luminosity": -0.3},
            "widgets": [{"id": "photo", "key": "photo", "position": "middleCentre", "data": {"beside": True, "height": 430}},
                        {"id": "time", "key": "time", "position": "middleCentre", "data": {}},
                        {"id": "search", "key": "search", "position": "middleCentre", "data": {}},
                        {"id": "links", "key": "links", "position": "middleCentre", "data": {}}]}


def plain(v, depth=0):
    """Only text, numbers, yes/no, and short lists and tables of them."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if -1e9 < v < 1e9 else 0
    if isinstance(v, str):
        return v[:20000]
    if depth < 3 and isinstance(v, list):
        return [plain(x, depth + 1) for x in v[:300]]
    if depth < 3 and isinstance(v, dict):
        return {str(k)[:40]: plain(x, depth + 1) for k, x in list(v.items())[:40]}
    return None


def clean_layout(had, secrets=None):
    """The page's widgets and background as they may be saved: known widgets, known places, plain values."""
    if not isinstance(had, dict):
        raise ValueError("Not a settings file")
    bg = had.get("background") if isinstance(had.get("background"), dict) else {}

    def num(v, low, high, otherwise):
        return min(high, max(low, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else otherwise
    good = {"background": {"blur": num(bg.get("blur"), 0, 50, 0), "luminosity": num(bg.get("luminosity"), -1, 1, -0.3)}, "widgets": []}
    sides = {str(k)[:120]: v for k, v in list((bg.get("sides") if isinstance(bg.get("sides"), dict) else {}).items())[:200] if v in ("left", "right", "tilt")}
    if sides:
        good["background"]["sides"] = sides
    seen = set()
    for w in (had.get("widgets") if isinstance(had.get("widgets"), list) else [])[:40]:
        if not isinstance(w, dict) or w.get("key") not in WIDGETS:
            continue
        wid = re.sub(r"[^A-Za-z0-9_-]", "", str(w.get("id") or ""))[:40] or "w%d" % len(seen)
        while wid in seen:
            wid += "x"
        seen.add(wid)
        one = {"id": wid, "key": w["key"], "position": w.get("position") if w.get("position") in POSITIONS else "middleCentre",
               "data": plain(w.get("data")) if isinstance(w.get("data"), dict) else {}}
        typed = one["data"].pop("password", "")
        if isinstance(typed, str) and typed and secrets is not None:
            secrets[wid] = typed
        one["data"].pop("saved", None)
        if secrets is not None and wid in secrets:
            one["data"]["saved"] = True
        if isinstance(w.get("size"), (int, float)) and not isinstance(w.get("size"), bool):
            one["size"] = num(w["size"], 4, 120, 24)
        if re.match(r"#[0-9a-fA-F]{6}$", str(w.get("colour") or "")):
            one["colour"] = w["colour"].lower()
        if re.match(r"[A-Za-z0-9 ,'\"-]{1,80}$", str(w.get("font") or "")):
            one["font"] = w["font"]
        good["widgets"].append(one)
    return good


def read_layout():
    try:
        return clean_layout(json.load(open(LAYOUT)), read_secrets())
    except (OSError, ValueError):
        return default_layout()


# ---- widgets that need the server: it asks, the page only shows -----------------------------

SECRETS = os.path.join(DATA, "secrets.json")     # passwords typed in the settings; never in git, never in the page
KEPT = os.path.join(HERE, "widgets.json")        # the last answers, so nothing is asked more often than needed
AGENT = {"User-Agent": "startpage-widgets/1.0"}
EVERY = {"minecraft": 50, "torrents": 50, "tailscale": 50, "weather": 900, "quote": 1800, "contributions": 3600}


def read_secrets():
    try:
        got = json.load(open(SECRETS))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_secrets(secrets):
    fd = os.open(SECRETS + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(secrets, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(SECRETS + ".new", SECRETS)


def fetch(url, data=None, headers=None, timeout=8):
    if not re.match(r"https?://", url or ""):
        raise ValueError("URL")
    req = urllib.request.Request(url, data=data, headers=dict(AGENT, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(4000000), r.headers


def w_torrents(d, secret, model):
    """qBittorrent's Web UI at the address given; logs in when a user name is set."""
    base = str(d.get("url") or "").strip().rstrip("/")
    if not base:
        return {"error": "URL not set"}
    head = {"Referer": base}
    if d.get("username"):
        _, h = fetch(base + "/api/v2/auth/login", urllib.parse.urlencode({"username": d["username"], "password": secret or ""}).encode(), head)
        sid = re.search(r"((?:SID|QBT_SID[^=;]*)=[^;]+)", h.get("Set-Cookie") or "")
        if not sid:
            return {"error": "Login failed"}
        head["Cookie"] = sid.group(1)
    info = json.loads(fetch(base + "/api/v2/transfer/info", headers=head)[0])
    going = json.loads(fetch(base + "/api/v2/torrents/info?filter=active", headers=head)[0])
    going = [t for t in going if float(t.get("progress", 0)) < 1 and not str(t.get("state", "")).lower().startswith(("stopped", "paused"))]
    going.sort(key=lambda t: -t.get("dlspeed", 0))
    return {"down": info.get("dl_info_speed", 0), "up": info.get("up_info_speed", 0), "active": len(going),
            "torrents": [{"name": str(t.get("name", "?"))[:200], "done": float(t.get("progress", 0)), "size": t.get("size", 0),
                          "eta": t.get("eta", 0), "speed": t.get("dlspeed", 0)} for t in going[:15]]}


def w_tailscale(d, secret, model):
    """The machines of the tailnet as this machine sees them: `tailscale status --json`, or the copy root left
    in tailscale.json where only root may ask (README), or else the Machines of start.org by ping."""
    st = None
    for cmd in ("tailscale", "/usr/local/bin/tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale"):
        try:
            r = subprocess.run([cmd, "status", "--json"], capture_output=True, text=True, timeout=8)
            if r.returncode == 0:
                st = json.loads(r.stdout)
                break
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
    if st is None:
        try:
            path = os.path.join(HERE, "tailscale.json")
            if time.time() - os.path.getmtime(path) < 900:
                st = json.load(open(path))
        except (OSError, ValueError):
            pass
    if st is None:
        out = [{"name": it["name"], "ip": it.get("address", ""), "online": it.get("state") == "up", "os": ""}
               for g in model["groups"] if g["kind"] == "machines" for it in g["items"]]
        return {"machines": out} if out else {"error": "No access to Tailscale"}

    def one(p, me=False):
        name = (p.get("DNSName") or "").split(".")[0] or p.get("HostName") or "?"
        return {"name": name, "ip": (p.get("TailscaleIPs") or [""])[0], "online": bool(me or p.get("Online")), "os": p.get("OS") or "", "self": me}
    peers = [one(p) for p in (st.get("Peer") or {}).values() if not p.get("ShareeNode") and "mullvad" not in (p.get("DNSName") or "")]
    peers.sort(key=lambda m: (not m["online"], m["name"].lower()))
    return {"machines": ([one(st["Self"], True)] if st.get("Self") else []) + peers}


WEATHER = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog", 51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
           56: "Freezing drizzle", 57: "Freezing drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
           71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Light showers", 81: "Showers", 82: "Heavy showers",
           85: "Snow showers", 86: "Snow showers", 95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail"}


def w_weather(d, secret, model):
    """Open-Meteo (open-meteo.com): the place by name, then its weather now. No account."""
    place = str(d.get("place") or "").strip()
    if not place:
        return {"error": "Location not set"}
    found = json.loads(fetch("https://geocoding-api.open-meteo.com/v1/search?count=1&language=en&format=json&name=" + urllib.parse.quote(place))[0])
    if not found.get("results"):
        return {"error": "Location not found"}
    p = found["results"][0]
    unit = "fahrenheit" if d.get("units") == "f" else "celsius"
    w = json.loads(fetch("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code"
                         "&daily=temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=1&temperature_unit=%s" % (p["latitude"], p["longitude"], unit))[0])
    c, day = w["current"], w["daily"]
    return {"place": p["name"], "temp": round(c["temperature_2m"]), "feels": round(c["apparent_temperature"]), "humidity": round(c["relative_humidity_2m"]),
            "text": WEATHER.get(c["weather_code"], ""), "high": round(day["temperature_2m_max"][0]), "low": round(day["temperature_2m_min"][0])}


class Quotes(html.parser.HTMLParser):
    """The quotes of a Wikiquote page: each top-level list item that has its source in a list under it."""
    def __init__(self):
        super().__init__()
        self.open, self.found, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "sup"):
            self.skip += 1
        elif tag == "li":
            self.open.append({"text": [], "under": []})
        elif tag == "br" and self.open:
            self.open[-1]["text"].append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "sup"):
            self.skip = max(0, self.skip - 1)
        elif tag == "li" and self.open:
            it = self.open.pop()
            text = "\n".join(re.sub(r"[ \t\r\f\v]+", " ", l).strip() for l in "".join(it["text"]).split("\n")).strip()
            if self.open:
                self.open[-1]["under"].append(text)
            elif it["under"] and 40 <= len(text) <= 420:
                self.found.append((text, it["under"][0]))

    def handle_data(self, data):
        if self.open and not self.skip:
            self.open[-1]["text"].append(data.replace("\n", " "))


def turn(d, count):
    """Which one of `count` it is this hour (or this day): the same for the whole hour, another the next."""
    span = 86400 if d.get("every") == "day" else 3600
    return (int((time.time() - time.timezone) // span) * 2654435761) % max(count, 1)


def w_quote(d, secret, model):
    """A quote from where the widget says: Wikiquote (quote of the day, or a page by theme or person; CC BY-SA),
    PoetryDB (poetrydb.org), ZenQuotes (zenquotes.io), a Bible verse (bible-api.com). Your own quotes need no server."""
    source = d.get("source") or "wikiquote"
    if source == "own":
        return {}
    if source == "theme":
        page = str(d.get("page") if d.get("theme") == "other" else d.get("theme") or "Love").strip()[:120]
        if not page:
            return {"error": "Page not set"}
        got = json.loads(fetch("https://en.wikiquote.org/w/api.php?action=parse&format=json&prop=text&formatversion=2&redirects=1&page=" + urllib.parse.quote(page))[0])
        if "parse" not in got:
            return {"error": "Page not found"}
        p = Quotes()
        p.feed(got["parse"]["text"])
        if not p.found:
            return {"error": "No quotes on that page"}
        text, under = p.found[turn(d, len(p.found))]
        by = under.split("\n")[0]
        by = by.split(";")[0] if len(by) > 90 else by
        by = by.split(",")[0] if len(by) > 90 else by
        return {"text": text, "author": by[:120], "url": "https://en.wikiquote.org/wiki/" + urllib.parse.quote(got["parse"]["title"].replace(" ", "_"))}
    if source == "poetry":
        poet = re.sub(r"[^\w .'-]", "", str(d.get("poet") or "")).strip()
        got = json.loads(fetch("https://poetrydb.org/" + ("author,random/%s;1" % urllib.parse.quote(poet) if poet else "random/1"))[0])
        if not isinstance(got, list) or not got:
            return {"error": "Poet not found"}
        poem, verses, verse = got[0], [], []
        for line in poem["lines"] + [""]:
            line = line.strip()
            if line and not re.match(r"^[\dIVXLC.]+$", line) and not re.search(r" - (Dante|Petrarca)$", line):
                verse.append(line)
            elif verse:
                verses.append(verse)
                verse = []
        if not verses:
            return {"error": "No answer"}
        verse = verses[0][:6]
        return {"text": "\n".join(verse)[:600], "author": "%s, %s" % (poem["author"], poem["title"][:80]), "url": ""}
    if source == "zen":
        got = json.loads(fetch("https://zenquotes.io/api/random")[0])
        return {"text": got[0]["q"], "author": got[0]["a"], "url": "https://zenquotes.io/"}
    if source == "bible":
        got = json.loads(fetch("https://bible-api.com/?random=verse")[0])
        return {"text": re.sub(r"\s+", " ", got["text"]).strip()[:600], "author": got["reference"], "url": ""}
    t = time.localtime()
    page = "Wikiquote:Quote of the day/%s %d, %d" % (time.strftime("%B", t), t.tm_mday, t.tm_year)
    got = json.loads(fetch("https://en.wikiquote.org/w/api.php?action=parse&format=json&prop=text&formatversion=2&page=" + urllib.parse.quote(page))[0])
    text = re.sub(r"<!--.*?-->|<(style|script)[^>]*>.*?</\1>", "", got["parse"]["text"], flags=re.S)
    text = re.sub(r"<(br|/p|/td|/tr|/div|/li)[^>]*>", "\n", text)
    lines = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", l))).strip() for l in text.split("\n")]
    lines = [l for l in lines if l]
    who = next((i for i, l in enumerate(lines) if re.match(r"^(~.+~|[\u2014\u2013-] ?\S.*)$", l)), None)
    if who is None or who == 0:
        return {"error": "No quote today"}
    quote = " ".join(lines[:who]).strip("\u201c\u201d\" ")
    return {"text": quote[:1500], "author": lines[who].strip("~\u2014\u2013- "), "url": "https://en.wikiquote.org/wiki/" + urllib.parse.quote(page.replace(" ", "_"))}


def git_days(folder, author):
    """Commits a day in the git repositories under a folder here, or on another machine as host:folder (over ssh)."""
    host, _, path = folder.rpartition(":")
    path = path.strip() or "."
    if host and not re.match(r"[A-Za-z0-9._@-]+$", host):
        return None
    code = r"""
import os, subprocess, sys, json
folder, author = sys.argv[1], sys.argv[2]
folder = os.path.expanduser(folder)
if not os.path.isdir(folder):
    print("null"); sys.exit()
repos, days = [], {}
for root, dirs, files in os.walk(folder):
    if root.count(os.sep) - folder.count(os.sep) > 3:
        dirs[:] = []
    elif ("HEAD" in files and "objects" in dirs) or ".git" in dirs:
        repos.append(root); dirs[:] = []
env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="*")
for repo in repos[:400]:
    cmd = ["git", "-C", repo, "log", "--all", "--since=53 weeks ago", "--date=short", "--format=%ad"] + (["--author=" + author] if author else [])
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, env=env).stdout
    except Exception:
        continue
    for day in out.split():
        days[day] = days.get(day, 0) + 1
print(json.dumps(days))
"""
    cmd = [sys.executable, "-", path, author] if not host else ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", host, "python3", "-", shlex.quote(path), shlex.quote(author)]
    try:
        return json.loads(subprocess.run(cmd, input=code, capture_output=True, text=True, timeout=90).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def source_days(d):
    """Contributions a day from one source, as {YYYY-MM-DD: count}; a text when it can't be had."""
    kind, user = d.get("service") or "github", str(d.get("user") or "").strip()
    host = str(d.get("host") or "").strip().rstrip("/")
    if kind == "local":
        folder = str(d.get("folder") or "").strip()
        if not folder:
            return "Folder not set"
        days = git_days(folder, user)
        return "Folder not found" if days is None else days
    if not re.match(r"[A-Za-z0-9._-]{1,60}$", user):
        return "User name not set"
    days = {}
    if kind == "github":
        page = fetch("https://github.com/users/%s/contributions" % user)[0].decode("utf-8", "replace")
        cells = {}
        for cell in re.findall(r"<td[^>]*data-date=[^>]*>", page):
            day, cid = re.search(r'data-date="([\d-]+)"', cell), re.search(r'\bid="([^"]+)"', cell)
            if day and cid:
                cells[cid.group(1)] = day.group(1)
        for cid, text in re.findall(r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>([^<]*)</tool-tip>', page):
            n = re.match(r"\s*([\d,]+) contribution", text)
            if cid in cells and n:
                days[cells[cid]] = int(n.group(1).replace(",", ""))
        return days if cells else "User not found"
    if kind == "gitlab":
        return json.loads(fetch((host or "https://gitlab.com") + "/users/%s/calendar.json" % user)[0])
    if kind == "codeberg" or not host:
        host = "https://codeberg.org"
    for x in json.loads(fetch(host + "/api/v1/users/%s/heatmap" % user)[0]):   # codeberg, forgejo, gitea
        day = time.strftime("%Y-%m-%d", time.localtime(x["timestamp"]))
        days[day] = days.get(day, 0) + x["contributions"]
    return days


def w_contributions(d, secret, model):
    """Contributions a day over the last year, added up over every source: GitHub, GitLab, Codeberg, any Forgejo or Gitea,
    and the git repositories in a folder here or on another machine."""
    sources = [x for x in d.get("sources") or [] if isinstance(x, dict)][:8] or [d]
    total, failed, each = {}, [], []
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - 371 * 86400))
    for src in sources:
        try:
            got = source_days(src)
        except Exception:
            got = "No answer"
        if isinstance(got, str):
            failed.append(got)
            each.append(None)
            continue
        each.append(sum(int(v) for k, v in got.items() if re.match(r"\d{4}-\d\d-\d\d$", str(k)) and str(k) >= since and int(v) > 0))
        for k, v in got.items():
            if re.match(r"\d{4}-\d\d-\d\d$", str(k)) and int(v) > 0:
                total[k] = total.get(k, 0) + int(v)
    if failed and len(failed) == len(sources):
        return {"error": failed[0]}
    total = {k: v for k, v in total.items() if k >= since}
    top = sorted(total.values())
    cut = [top[int(len(top) * q)] for q in (.25, .5, .75)] if top else [1, 2, 3]
    out = {"levels": {k: 1 + sum(v > c for c in cut) for k, v in total.items()}, "counts": total, "total": sum(total.values()), "each": each}
    if failed:
        out["note"] = failed[0]
    return out


def w_minecraft(d, secret, model):
    """Any Minecraft (Java) servers, asked the way the game's server list asks: players now and the most allowed."""
    servers = [x for x in d.get("servers") or [] if isinstance(x, dict)][:12] or ([{"address": d.get("address"), "label": d.get("label")}] if d.get("address") else [])
    if not servers:
        return {"error": "Address not set"}

    def one(x):
        target = str(x.get("address") or "").strip()
        if not re.match(r"[A-Za-z0-9._-]+(:\d{1,5})?$", target):
            return {"error": "Address not set" if not target else "Address not valid"}
        got = minecraft(target if ":" in target else target + ":25565")
        return {k: got[k] for k in ("motd", "online", "max", "names", "version")} if got else {"error": "No answer"}
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        return {"servers": list(pool.map(one, servers))}


SERVER = {"minecraft": w_minecraft, "torrents": w_torrents, "tailscale": w_tailscale, "weather": w_weather, "quote": w_quote, "contributions": w_contributions}


def widget_answers(layout, model, now):
    """What each server widget shows, keyed by its id; asked again only when its settings changed or its time is up."""
    try:
        kept = json.load(open(KEPT))
    except (OSError, ValueError):
        kept = {}
    secrets, out, jobs = read_secrets(), {}, {}
    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        for w in layout["widgets"]:
            fn = SERVER.get(w["key"])
            if not fn:
                continue
            sig = hashlib.sha256(json.dumps([w["key"], w["data"], secrets.get(w["id"], "")], sort_keys=True).encode()).hexdigest()
            had = kept.get(w["id"])
            due = EVERY[w["key"]]
            if w["key"] == "quote" and w["data"].get("source") not in (None, "wikiquote"):      # a new one each hour or each day, as chosen
                due = 86400 - 120 if w["data"].get("every") == "day" else 3600 - 120
            if had and had["sig"] == sig and now - had["at"] < due and "error" not in had["value"]:
                out[w["id"]] = had
            else:
                jobs[w["id"]] = (sig, had, pool.submit(fn, w["data"], secrets.get(w["id"], ""), model))
        for wid, (sig, had, job) in jobs.items():
            try:
                value = job.result(timeout=25)
            except Exception:
                value = had["value"] if had and had["sig"] == sig and now - had["at"] < 6 * 3600 and "error" not in had["value"] else {"error": "No answer"}
                out[wid] = {"sig": sig, "at": had["at"] if had and value is had["value"] else now - 10 ** 6, "value": value}
                continue
            out[wid] = {"sig": sig, "at": now, "value": value}
    write_whole(KEPT, json.dumps(out))
    return {wid: x["value"] for wid, x in out.items()}


def page_data(model, now, look):
    """What the page draws from: the links with their state, the pictures there are, the widgets."""
    links, layout = [], read_layout()
    for gi, g in enumerate(model["groups"]):
        if g["kind"] not in ("services", "bookmarks"):
            continue
        for ii, it in enumerate(g["items"]):
            state, st, small = it.get("state"), it.get("stats") if g["kind"] == "services" else None, ""
            down = g["kind"] == "services" and state not in (None, "up")
            if down:
                small = "down"
            elif st and st["kind"] == "qbittorrent":
                small = size(st["down"]) + "/s"
            elif st and st["kind"] == "minecraft":
                small = "%d/%d" % (st["online"], st["max"])
            links.append({"g": gi, "i": ii, "name": it["name"], "url": it["url"], "note": it["note"], "down": down, "small": small,
                          "icon": "icons/" + it["picture"] if it.get("picture") else ""})
    return {"title": model["settings"].get("title", "start"), "port": model["settings"].get("edit_port", "8934"), "checked": now,
            "links": links, "photos": look["photos"], "day": look["top/day"], "night": look["top/night"], "layout": layout,
            "widgets": widget_answers(layout, model, now)}


def render(data):
    """The page itself is a frame; page.js draws the widgets from the data inside it."""
    blob = json.dumps(data).replace("<", "\\u003c")
    plain_links = "".join('<li><a href="%s" rel="noreferrer">%s</a>%s</li>' % (E(l["url"]), E(l["name"]), " (down)" if l["down"] else "") for l in data["links"])
    page = """<!doctype html>
<html lang="en" class="js">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<title>TITLE</title>
<noscript><meta http-equiv="refresh" content="120"><style>.js #bg, .js #widgets { opacity: 1 }</style></noscript>
<link rel="icon" type="image/png" sizes="32x32" href="favicon-32.png">
<link rel="icon" type="image/png" sizes="512x512" href="favicon-512.png">
<link rel="apple-touch-icon" href="favicon-180.png">
<link rel="preload" href="fonts/ZenAntique-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="page.css?CSS">
<script id="data" type="application/json">BLOB</script>
<script src="page.js?JS" defer></script>
</head>
<body>
<div id="bg"></div><div id="shade"></div>
<div id="widgets"><noscript><ul class="plain">LINKS</ul></noscript></div>
<div id="overlay"></div>
<div id="settings" hidden></div>
</body>
</html>
"""
    for k, v in (("TITLE", E(data["title"])), ("CSS", stamp("page.css")), ("JS", stamp("page.js")), ("LINKS", plain_links), ("BLOB", blob)):
        page = page.replace(k, v, 1)
    return page


def write_page(data):
    write_whole(os.path.join(OUT, "data.json"), json.dumps(data))
    write_whole(os.path.join(OUT, "index.html"), render(data))


PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def pictures(folder):
    try:
        return sorted(folder + "/" + n for n in os.listdir(os.path.join(DATA, folder)) if n.lower().endswith(PICTURES) and not n.startswith("."))
    except OSError:
        return []


PLACES = ("top/day", "top/night", "bottom/day", "bottom/night")


def find_look(now):
    """Every picture there is (the page picks among them on each visit), and one choice for a browser without scripts.
    backgrounds/top is behind the clock, backgrounds/bottom behind the menu; each has day and night,
    and an empty one borrows from the other time of day."""
    look = {"photos": pictures("photos")}
    for p in PLACES:
        look[p] = pictures("backgrounds/" + p)
    hour = time.localtime(now).tm_hour
    when, other = ("night", "day") if hour >= 20 or hour < 7 else ("day", "night")
    first = {}
    for part in ("top", "bottom"):
        some = look["%s/%s" % (part, when)] or look["%s/%s" % (part, other)]
        if some:
            first[part] = random.choice(some)
    if first.get("top"):
        first["right"] = bool(re.search(r"\.right\.[a-z]+$", first["top"], re.I))
    if look["photos"]:
        first["photo"] = random.choice(look["photos"])
    look["first"] = first
    return look


# ---- what was: a few kept measures for the graphs ----------------------------

PAST = os.path.join(HERE, "history.json")


def remember(model, sysinfo, now):
    """Speeds each minute for an hour, players each half hour for a day, cpu each five minutes for six hours."""
    try:
        past = json.load(open(PAST))
    except (OSError, ValueError):
        past = {}
    alive = set()

    def add(key, value, every, keep):
        alive.add(key)
        line = past.setdefault(key, [])
        if not line or now - line[-1][0] >= every - 20:
            line.append([now, value])
        del line[:-keep]

    for g in model["groups"]:
        for it in g["items"] if g["kind"] == "services" else []:
            st = it.get("stats")
            if st and st["kind"] == "qbittorrent":
                add("speed:" + it["name"], st["down"], 60, 60)
            elif st and st["kind"] == "minecraft":
                add("players:" + it["name"], st["online"], 1800, 48)
            elif it.get("widget"):
                alive.update(k for k in past if k.endswith(":" + it["name"]))   # no answer this time: keep what was
    for f in model.get("found", []):
        add("players:@" + f["machine"], f["stats"]["online"], 1800, 48)
    for host, a in sysinfo.items():
        y = a.get("sys")
        alive.update(("cpu:" + host, "count:" + host))
        if not y or "busy" not in y:    # a system that doesn't count its busy time: no CPU graph
            continue
        was = past.get("count:" + host)
        if not was or now - was[0] >= 280 or y["all"] < was[2]:
            if was and y["all"] > was[2] and now - was[0] < 3600:
                add("cpu:" + host, round(100 * (y["busy"] - was[1]) / (y["all"] - was[2]), 1), 300, 72)
            past["count:" + host] = [now, y["busy"], y["all"]]
    for key in [k for k in past if k not in alive]:
        del past[key]
    write_whole(PAST, json.dumps(past))
    return past


def stamp(name):
    try:
        return "%d" % os.path.getmtime(os.path.join(HERE, name))
    except OSError:
        return "0"


def write_whole(path, data):
    """The old file or the new one, never half of one (also after a power cut)."""
    tmp = path + ".new"
    with open(tmp, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def copy_files():
    """The stylesheet, scripts, font and skies next to the page, when they changed."""
    try:
        os.remove(os.path.join(OUT, "edit.js"))    # the editor before the settings panel
    except OSError:
        pass
    for name in ("page.css", "page.js", "favicon-32.png", "favicon-180.png", "favicon-512.png"):
        src, dst = os.path.join(HERE, name), os.path.join(OUT, name)
        if name.startswith("favicon") and os.path.exists(os.path.join(DATA, name)):   # the owner's own icon, when there is one
            src = os.path.join(DATA, name)
        if not os.path.exists(dst) or os.path.getmtime(src) > os.path.getmtime(dst) or os.path.getsize(src) != os.path.getsize(dst):
            write_whole(dst, open(src, "rb").read())
    for old in ("backgrounds/day", "backgrounds/night"):   # where the pictures were before top and bottom
        shutil.rmtree(os.path.join(OUT, old), ignore_errors=True)
    for folder in ("photos", "fonts") + tuple("backgrounds/" + p for p in PLACES):
        os.makedirs(os.path.join(OUT, folder), exist_ok=True)
        want = {p.rsplit("/", 1)[1] for p in pictures(folder)} if folder != "fonts" else {
            n for n in os.listdir(os.path.join(HERE, folder)) if n.endswith(".woff2")}
        for name in want:
            src, dst = os.path.join(HERE if folder == "fonts" else DATA, folder, name), os.path.join(OUT, folder, name)
            if not os.path.exists(dst) or os.path.getmtime(src) > os.path.getmtime(dst) or os.path.getsize(src) != os.path.getsize(dst):
                write_whole(dst, open(src, "rb").read())
        for name in os.listdir(os.path.join(OUT, folder)):   # pictures that are gone
            if name not in want:
                os.remove(os.path.join(OUT, folder, name))


def first_run():
    """data/ for a new install: the example links and layout, and the pictures that come with the program.
    Only what is missing is put there; nothing of the owner's is ever replaced."""
    os.makedirs(DATA, exist_ok=True)
    if not os.path.exists(CONF):    # a new install gets the Markdown one
        write_whole(os.path.join(DATA, "start.md"), open(os.path.join(HERE, "example", "start.md"), "rb").read())
        find_conf()
    if not os.path.exists(os.path.join(DATA, "layout.json")) and os.path.exists(os.path.join(HERE, "example", "layout.json")):
        write_whole(os.path.join(DATA, "layout.json"), open(os.path.join(HERE, "example", "layout.json"), "rb").read())
    if not os.path.isdir(os.path.join(DATA, "backgrounds")):
        for place in PLACES:
            src = os.path.join(HERE, "backgrounds", place)
            os.makedirs(os.path.join(DATA, "backgrounds", place), exist_ok=True)
            for name in (os.listdir(src) if os.path.isdir(src) else []):
                if name.lower().endswith(PICTURES):
                    write_whole(os.path.join(DATA, "backgrounds", place, name), open(os.path.join(src, name), "rb").read())
    os.makedirs(os.path.join(DATA, "photos"), exist_ok=True)
    if not os.path.exists(os.path.join(DATA, ".gitignore")):   # for an owner who keeps data/ in git: passwords and half-written files stay out
        write_whole(os.path.join(DATA, ".gitignore"), "secrets.json\nremoved/\n*.new\n*.part\n*.try\n")


def build(wait=False):
    os.makedirs(OUT, exist_ok=True)
    lock = open(os.path.join(OUT, ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))   # one run at a time; the lock dies with the run
    except OSError:
        return
    now = int(time.time())
    model = read_org(CONF)
    sysinfo = gather(model, now)
    past = remember(model, sysinfo, now)
    copy_files()
    write_whole(os.path.join(OUT, ".model.json"), json.dumps({"groups": [
        {"kind": g["kind"], "items": [{"name": it["name"], "address": it.get("address", ""), "state": it.get("state")} for it in g["items"]]}
        for g in model["groups"] if g["kind"] == "machines"]}))
    write_page(page_data(model, now, find_look(now)))


def main():
    first_run()
    if sys.argv[1:] == ["--config"]:
        model = read_org(CONF)
        model["kinds"] = KINDS
        print(json.dumps(model))
    elif sys.argv[1:] == ["--save"]:
        try:
            model = clean(json.load(sys.stdin))
        except ValueError as e:
            print(str(e))
            sys.exit(2)
        text = write_org(model)
        if read_org_text(text) != model:   # what was written must read back the same
            print("couldn't write that down safely; nothing was changed")
            sys.exit(2)
        write_whole(CONF, text)
        build(wait=True)
    elif sys.argv[1:] == ["--layout"]:      # the widgets and background as changed on the page; the links stay as last checked
        try:
            secrets = read_secrets()
            before = json.dumps(secrets, sort_keys=True)
            layout = clean_layout(json.load(sys.stdin), secrets)
        except ValueError as e:
            print(str(e) or "Not a settings file")
            sys.exit(2)
        secrets = {k: v for k, v in secrets.items() if any(w["id"] == k for w in layout["widgets"])}
        if json.dumps(secrets, sort_keys=True) != before:
            write_secrets(secrets)
        write_whole(LAYOUT, json.dumps(layout, indent=1, ensure_ascii=False) + "\n")
        try:
            data = json.load(open(os.path.join(OUT, "data.json")))
        except (OSError, ValueError):
            return build(wait=True)
        data["layout"] = layout
        try:
            model = json.load(open(os.path.join(OUT, ".model.json")))
        except (OSError, ValueError):
            model = {"groups": []}
        data["widgets"] = widget_answers(layout, model, int(time.time()))
        write_page(data)
    elif sys.argv[1:] == ["--pictures"]:    # only the pictures next to the page, after one was added or removed
        os.makedirs(OUT, exist_ok=True)
        copy_files()
        try:
            data = json.load(open(os.path.join(OUT, "data.json")))
            look = find_look(int(time.time()))
            data.update(photos=look["photos"], day=look["top/day"], night=look["top/night"])
            write_page(data)
        except (OSError, ValueError):
            pass
    else:
        build()


def read_org_text(text):
    tmp = CONF + ".try"
    write_whole(tmp, text)
    try:
        return read_org(tmp)
    finally:
        os.remove(tmp)


if __name__ == "__main__":
    main()
