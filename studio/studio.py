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
  python studio/studio.py compare before.stl + rock cuts=60   (A + B: .stl path or ring)
  python studio/studio.py bench rock desert --runs 3
  python studio/studio.py sweep rock cuts --steps 0,25,50,75,100 --views hero,top
  python studio/studio.py stop

compare  exports rings to studio/.cache/, then runs studio/meshcmp.py: volume, area, surface
         distance both ways, watertightness, and a verdict ("same form" = p95 < --tol mm and
         volume within 0.5%). Use it to prove a faster generator still makes the same ring.
bench    cold live builds: the server is restarted before every run so its result cache cannot
         answer, then one production /export. Prints min/median ms, faces, STL bytes, peak RSS.
sweep    one contact sheet, one row per step of one control, plus a line of numbers per step.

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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE = os.path.join(HERE, ".cache")
PORT = int(os.environ.get("STUDIO_PORT", "8765"))
_SUFFIX = "" if PORT == 8765 else "-%d" % PORT     # one state and log file per private server
STATE = os.path.join(CACHE, "server%s.json" % _SUFFIX)
LOG = os.path.join(CACHE, "server%s.log" % _SUFFIX)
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
    log = open(LOG, "w")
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
    sys.exit("server did not start. Last lines of %s:\n%s" % (os.path.relpath(LOG, ROOT), tail_log()))


def tail_log(n=25):
    try:
        return "".join(open(LOG).readlines()[-n:])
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
    out = a.out or os.path.join(CACHE, label.replace(":", "_").replace("/", "_") + ".stl")
    n = export_stl(design, vals, out)
    print("%s -> %s (%d bytes, %d triangles)" % (label, out, n, (n - 84) // 50))


def shot_sheet(rings, views, size, out=None):
    """render rows of (design, vals, label) to one PNG; prints its path and one line per row"""
    if not os.path.isdir(os.path.join(HERE, "node_modules", "three")):
        subprocess.run(["npm", "install", "--no-audit", "--no-fund", "--silent"], cwd=HERE, check=True)
    os.makedirs(os.path.join(CACHE, "shots"), exist_ok=True)
    out = os.path.abspath(out or os.path.join(CACHE, "shots", time.strftime("%m%d_%H%M%S") + ".png"))
    job = dict(base=BASE, out=out, cell=size, views=[v.strip() for v in views.split(",") if v.strip()],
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


def cmd_shot(a):
    shot_sheet(split_rings(a.ring), a.views, a.size, a.out)


def cmd_sweep(a):
    steps = [int(x) for x in a.steps.split(",")]
    spec_of(a.design)
    rings = [parse_ring([a.design] + a.extra + ["%s=%d" % (a.control, v)]) for v in steps]
    shot_sheet(rings, a.views, a.size, a.out)


def export_stl(design, vals, out):
    body, _ = http("/export", {"design": design, "params": vals}, timeout=1800)
    open(out, "wb").write(body)
    return len(body)


def side_to_stl(words, tag):
    """one side of `compare`: an .stl path, or a ring exported to studio/.cache/ (own file per side, so
    `compare rock + rock` really builds twice and checks that the export repeats)"""
    if len(words) == 1 and words[0].lower().endswith(".stl"):
        if not os.path.isfile(words[0]):
            sys.exit("no such file: " + words[0])
        return words[0]
    design, vals, label = parse_ring(words)
    out = os.path.join(CACHE, "cmp%s_%s.stl" % (tag, label.replace(":", "_").replace("/", "_")))
    export_stl(design, vals, out)
    return out


def cmd_compare(a):
    sides, cur = [], []
    for w in a.ring + ["+"]:
        if w == "+":
            sides.append(cur)
            cur = []
        else:
            cur.append(w)
    if len(sides) != 2 or not all(sides):
        sys.exit("compare needs exactly two sides separated by +, e.g. compare rock + rock cuts=60")
    paths = [side_to_stl(s, t) for s, t in zip(sides, "AB")]
    import meshcmp
    print(json.dumps(meshcmp.compare(paths[0], paths[1], a.tol, a.samples), separators=(",", ":")))


def tree_rss_kb(root_pid):
    """peak resident memory (VmHWM, kB) summed over the server's process group, or None off Linux"""
    total = None
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                stat = open("/proc/%s/stat" % pid).read()
                if int(stat.rsplit(")", 1)[1].split()[2]) != root_pid:      # field 5: process group
                    continue
                for line in open("/proc/%s/status" % pid):
                    if line.startswith("VmHWM:"):
                        total = (total or 0) + int(line.split()[1])
            except (OSError, ValueError, IndexError):
                continue
    except OSError:
        return None
    return total


def cmd_bench(a):
    for design, vals, label in split_rings(a.ring):
        times, info, rss = [], {}, 0
        for _ in range(a.runs):
            stop()
            ensure_server()
            t0 = time.time()
            body, hdr = http("/generate", {"design": design, "params": vals, "client": "studio-bench"})
            times.append((time.time() - t0) * 1000)
            info = json.loads(urllib.parse.unquote(hdr.get("X-Info", "%7B%7D")))
            rss = max(rss, tree_rss_kb(json.load(open(STATE))["pid"]) or 0)
        t0 = time.time()
        body, _ = http("/export", {"design": design, "params": vals}, timeout=1800)
        export_ms = (time.time() - t0) * 1000
        rss = max(rss, tree_rss_kb(json.load(open(STATE))["pid"]) or 0)
        row = {"live_ms_min": round(min(times)), "live_ms_median": round(sorted(times)[len(times) // 2]),
               "runs": a.runs, "faces": info.get("faces"), "export_ms": round(export_ms),
               "stl_bytes": len(body), "stl_triangles": (len(body) - 84) // 50}
        if rss:
            row["peak_rss_mb"] = round(rss / 1024)
        print(label, json.dumps(row))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("compare", help="compare two STLs or rings: compare A + B [--tol mm] [--samples N]")
    p.add_argument("ring", nargs="+", help="A + B, each an .stl path or a ring (words), e.g. before.stl + rock cuts=60")
    p.add_argument("--tol", type=float, default=0.02, help="p95 surface distance tolerance, mm (default 0.02)")
    p.add_argument("--samples", type=int, default=20000, help="surface samples per mesh (default 20000)")
    p = sub.add_parser("bench", help="time cold live builds and one export: bench <ring...> [--runs 3]")
    p.add_argument("ring", nargs="+")
    p.add_argument("--runs", type=int, default=3, help="live builds per ring (default 3). The private server is "
                   "restarted before each run so the server's result cache cannot answer; the time is the "
                   "/generate request only, on a freshly started server")
    p = sub.add_parser("sweep", help="contact sheet of one control: sweep <design> <control> [--steps ...]")
    p.add_argument("design")
    p.add_argument("control")
    p.add_argument("extra", nargs="*", help="other control=value words held fixed")
    p.add_argument("--steps", default="0,25,50,75,100", help="values, comma separated (default 0,25,50,75,100)")
    p.add_argument("--views", default="hero,top")
    p.add_argument("--size", type=int, default=384, help="pixels per view (default 384)")
    p.add_argument("-o", "--out")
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
    {"info": cmd_info, "build": cmd_build, "stl": cmd_stl, "shot": cmd_shot, "compare": cmd_compare,
     "bench": cmd_bench, "sweep": cmd_sweep}[a.cmd](a)


if __name__ == "__main__":
    main()
