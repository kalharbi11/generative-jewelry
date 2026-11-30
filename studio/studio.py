#!/usr/bin/env python3
"""
Studio tools: build a ring, read its numbers, and take screenshots, without
opening a browser yourself. Everything goes through a private local copy of
server.py, so what you see is exactly what the website would show.

  python studio/studio.py info  rock
  python studio/studio.py build rock cuts=80 cuts_seed=3 size=7
  python studio/studio.py shot  rock cuts=80 --views hero,top,detail -o out.png
  python studio/studio.py shot  "rock:50-59-84-17-51/0.3.0.0.0/8.5" desert
  python studio/studio.py stl   rock cuts=80 -o ring.stl
  python studio/studio.py stop

A ring is written as   <design>[:<specimen code>] [control=0..100] [control_seed=N] [size=N]
Several rings in one `shot` (separate them with `+`) become rows of one sheet:
  python studio/studio.py shot rock cuts=20 + rock cuts=80

The local server restarts by itself when any .py file changed. See studio/README.md.
"""
import argparse
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(HERE, ".cache")
STATE = os.path.join(CACHE, "server.json")
PORT = int(os.environ.get("STUDIO_PORT", "8765"))
BASE = "http://127.0.0.1:%d" % PORT


def http(path, body=None, timeout=600):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), dict(r.headers)


def healthy():
    try:
        return http("/health", timeout=2)[0] == b"ok"
    except Exception:
        return False


def newest_source():
    files = glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "seeds", "**", "*.py"), recursive=True)
    return max(os.path.getmtime(f) for f in files)


def stop():
    try:
        st = json.load(open(STATE))
        os.killpg(st["pid"], signal.SIGTERM)
    except Exception:
        pass
    if os.path.exists(STATE):
        os.remove(STATE)


def ensure_server():
    """start (or restart after a code change) the private server; returns when it answers"""
    os.makedirs(CACHE, exist_ok=True)
    st = None
    try:
        st = json.load(open(STATE))
    except Exception:
        pass
    if st and healthy() and st.get("started", 0) >= newest_source():
        return
    stop()
    env = dict(os.environ, PORT=str(PORT), HOST="127.0.0.1", FIELD="0")
    env.pop("EXPORT_KEY", None)
    py = os.environ.get("STUDIO_PYTHON") or shutil.which("pypy3") or sys.executable
    log = open(os.path.join(CACHE, "server.log"), "w")
    started = time.time()
    p = subprocess.Popen([py, os.path.join(ROOT, "server.py")], cwd=ROOT, env=env, stdout=log, stderr=log,
                         start_new_session=True)
    for _ in range(600):
        if healthy():
            json.dump({"pid": p.pid, "started": started}, open(STATE, "w"))
            return
        if p.poll() is not None:
            break
        time.sleep(0.2)
    sys.exit("server did not start. Last lines of studio/.cache/server.log:\n" + tail_log())


def tail_log(n=25):
    try:
        return "".join(open(os.path.join(CACHE, "server.log")).readlines()[-n:])
    except Exception:
        return ""


SPECS = {}


def spec_of(design):
    if design not in SPECS:
        SPECS[design] = json.loads(http("/params?design=" + design)[0])
        if SPECS[design].get("design") != design:
            names = [d["name"] for d in SPECS[design].get("designs", [])]
            sys.exit("unknown design %r. Available: %s" % (design, ", ".join(names)))
    return SPECS[design]


def parse_ring(words):
    """['rock:50-..../0.../8.5', 'cuts=80', 'size=7'] -> (design, values dict, label)"""
    head, kvs = words[0], words[1:]
    design, _, code = head.partition(":")
    sp = spec_of(design)
    controls, seeds, rs = sp["controls"], sp["seeds"], sp["ring_size"]
    vals = dict((c, 50) for c in controls)
    vals.update((s, 0) for s in seeds)
    vals["ring_size"] = rs.get("default", 8.5)
    if code:
        parts = code.replace("r=", "").split("/")
        for c, v in zip(controls, parts[0].split("-")):
            vals[c] = int(v)
        if len(parts) > 1:
            for s, v in zip(seeds, parts[1].split(".")):
                vals[s] = int(v)
        if len(parts) > 2:
            vals["ring_size"] = float(parts[2])
    for kv in kvs:
        k, _, v = kv.partition("=")
        if k in ("size", "ring_size"):
            vals["ring_size"] = float(v)
        elif k in vals:
            vals[k] = int(v)
        else:
            sys.exit("%s has no control %r. Controls: %s; seeds: %s; size" % (design, k, ", ".join(controls), ", ".join(seeds)))
    code = "-".join(str(vals[c]) for c in controls) + "/" + ".".join(str(vals[s]) for s in seeds) + "/%g" % vals["ring_size"]
    return design, vals, "%s:%s" % (design, code)


def split_rings(words):
    rings, cur = [], []
    for w in words:
        if w == "+":
            rings.append(cur)
            cur = []
        elif cur and "=" not in w:      # a new design name starts a new ring
            rings.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        rings.append(cur)
    return [parse_ring(r) for r in rings]


def hash_of(design, label):
    code = label.split(":", 1)[1]
    return "#" + ("" if design == "rock" else design + "/") + "r=" + code


def cmd_info(a):
    sp = spec_of(a.ring[0])
    print(json.dumps({k: sp[k] for k in ("design", "version", "controls", "seeds", "ring_size")}, indent=1))
    print("available:", ", ".join("%s%s" % (d["name"], "" if d["available"] else " (unavailable: %s)" % d.get("error"))
                                  for d in sp["designs"]))


def cmd_build(a):
    for design, vals, label in split_rings(a.ring):
        t0 = time.time()
        try:
            body, hdr = http("/generate", {"design": design, "params": vals, "client": "studio"})
        except urllib.error.HTTPError as e:
            print(label, "FAILED", e.code, e.read().decode()[:600])
            continue
        info = json.loads(urllib.parse.unquote(hdr.get("X-Info", "%7B%7D")))
        info["wall_ms"] = int((time.time() - t0) * 1000)
        info["mesh_bytes"] = len(body)
        print(label)
        print(json.dumps(info, indent=1, sort_keys=True))


def cmd_stl(a):
    design, vals, label = split_rings(a.ring)[0]
    body, _ = http("/export", {"design": design, "params": vals}, timeout=1800)
    out = a.out or os.path.join(CACHE, label.replace(":", "_").replace("/", "_") + ".stl")
    open(out, "wb").write(body)
    print("%s -> %s (%d bytes, %d triangles)" % (label, out, len(body), (len(body) - 84) // 50))


def cmd_shot(a):
    rings = split_rings(a.ring)
    if not os.path.isdir(os.path.join(HERE, "node_modules", "three")):
        subprocess.run(["npm", "install", "--no-audit", "--no-fund", "--silent"], cwd=HERE, check=True)
    os.makedirs(os.path.join(CACHE, "shots"), exist_ok=True)
    out = os.path.abspath(a.out or os.path.join(CACHE, "shots", time.strftime("%m%d_%H%M%S") + ".png"))
    job = dict(base=BASE, out=out, cell=a.size, views=a.views.split(","),
               specs=[dict(label=label, hash=hash_of(d, label)) for d, _v, label in rings])
    r = subprocess.run(["node", os.path.join(HERE, "shot.js"), json.dumps(job)], capture_output=True, text=True)
    if r.returncode:
        sys.exit("shot failed: " + r.stderr.strip() + "\n" + tail_log(8))
    res = json.loads(r.stdout.strip().splitlines()[-1])
    print(out)
    for row in res["rows"]:
        i = row["info"] or {}
        keep = dict((k, i[k]) for k in ("weight_g", "min_wall_mm", "band_width_mm", "ms") if k in i)
        print(" ", row["label"], json.dumps(keep))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("info", "build", "stl", "shot"):
        p = sub.add_parser(name)
        p.add_argument("ring", nargs="+")
        if name in ("stl", "shot"):
            p.add_argument("-o", "--out")
        if name == "shot":
            p.add_argument("--views", default="hero,front,top,detail")
            p.add_argument("--size", type=int, default=384, help="pixels per view (default 384)")
    sub.add_parser("stop")
    a = ap.parse_args()
    if a.cmd == "stop":
        return stop()
    ensure_server()
    {"info": cmd_info, "build": cmd_build, "stl": cmd_stl, "shot": cmd_shot}[a.cmd](a)


if __name__ == "__main__":
    main()
