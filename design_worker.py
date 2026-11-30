# -*- coding: utf-8 -*-
"""
Design helper: runs one ring script (e.g. desert_ring.py) in regular Python
(CPython + numpy) for server.py, which itself runs on PyPy for speed.
server.py starts it automatically; you never run it by hand.

    python3 design_worker.py desert_ring

Protocol on stdin / stdout (one request at a time):
  request : one JSON line  {"cmd": "map" | "build", "args": {...}, "kind": "mesh" | "stl", "cache": "live"}
  reply   : one JSON line  {"ok": true, ..., "len": N}  followed by N raw bytes
The first reply (sent on start) carries the design's controls, seeds, size range and version.
Anything the ring script prints goes to stderr (the server log), never into the pipe.
"""
import importlib
import json
import os
import struct
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import glob  # noqa: E402
for _d in sorted(glob.glob(os.path.join(HERE, "seeds", "*", ""))):   # every seed folder is importable
    sys.path.insert(0, _d)

PIPE_OUT = sys.stdout.buffer
sys.stdout = sys.stderr              # stray prints from the ring script go to the log


def _plain(o):
    """numpy numbers -> plain Python for JSON"""
    if hasattr(o, "item"):
        return o.item()
    if hasattr(o, "tolist"):
        return o.tolist()
    return str(o)


def reply(head, body=b""):
    head["len"] = len(body)
    PIPE_OUT.write(json.dumps(head, default=_plain).encode("utf-8") + b"\n")
    if body:
        PIPE_OUT.write(body)
    PIPE_OUT.flush()


def mesh_bytes(out):
    """indexed quad mesh for the page: int32 -2, nv, nq, float32 xyz * nv, uint32 quad * nq"""
    import numpy as np
    V = np.ascontiguousarray(out["verts"], "<f4")
    F = np.ascontiguousarray(out["faces"], "<u4")
    return struct.pack("<iii", -2, len(V), len(F)) + V.tobytes() + F.tobytes()


def main():
    try:
        mod = importlib.import_module(sys.argv[1])
    except Exception as e:
        traceback.print_exc()
        reply({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})
        return
    reply({"ok": True, "spec": dict(controls=list(mod.CONTROLS), seeds=list(mod.SEEDS),
                                    ring_size=mod.RING_SIZE, version=mod.VERSION)})
    caches = {}
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            args = req.get("args") or {}
            if req.get("cmd") == "map":
                _P, used = mod.map_controls(**args)
                reply({"ok": True, "used": used})
            elif req.get("cmd") == "build":
                out, info = mod.build_ring(cache=caches.setdefault(req.get("cache", "live"), {}), **args)
                if out is None:
                    reply({"ok": False, "info": info, "error": info.get("error")})
                    continue
                body = mesh_bytes(out) if req.get("kind", "mesh") == "mesh" else mod.stl_bytes(out)
                info.pop("resolved", None)
                reply({"ok": True, "info": info, "faces": len(out["faces"])}, body)
            else:
                reply({"ok": False, "error": "unknown command"})
        except Exception as e:
            traceback.print_exc()
            reply({"ok": False, "error": "%s: %s" % (type(e).__name__, e)})


if __name__ == "__main__":
    main()
