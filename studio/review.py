"""
Scripted checks and the scripted review (no model, no tokens). Called by studio.py:

  python studio/studio.py check  [design ...] [--quick]
  python studio/studio.py review <ring> [-o dir] [--before <stl or ring>] [--no-shots] [--runs N]

check   every seed (or the named ones): live builds at default, all-0 and all-100 controls, and at
        ring sizes 3 and 16; production exports of the default ring and of all-100 at size 3.
        Fails on a build error, a wall under the seed's floor, a bore that does not match the ring
        size, or an export with open edges (non-manifold edges: WARN, see LIMITS). Exit 1 on any FAIL. Used by .github/workflows/check.yml.
review  one folder: report.md (summary table first, one section per check, each ending in
        PASS / WARN / FAIL by rule), report.json, and small PNG sheets. See studio/README.md.

All thresholds are in LIMITS below. A seed can override any of them in LIMITS["per_seed"].
"""
import json
import os
import re
import sys
import time

import studio as S

# ---------------------------------------------------------------------------------------------
# thresholds: the only place they live
# ---------------------------------------------------------------------------------------------
LIMITS = {
    "bore_tol_mm": 0.05,              # inner diameter vs 11.63 + 0.8128 * US size
    "wall_slack_mm": 0.0,             # how far the reported min wall may sit under the seed's floor
    "weight_g": (2.0, 14.0),          # silver 925; WARN outside
    "live_ms": (3000, 8000),          # cold live build: WARN above the first, FAIL above the second
    "export_s": (90, 300),            # production export
    "stl_mb": (40, 80),
    "rss_mb": (1500, 3000),           # summed peak memory of the private server's processes
    "sizes": (3.0, 16.0),             # the ring sizes every check also builds
    # an export with open (boundary) edges is not watertight: always FAIL. Non-manifold edges (one edge shared
    # by four faces, where two parts touch along a line) leave it closed but pinched: this verdict.
    "nonmanifold": "WARN",
    "per_seed": {
        # desert counts its wall in whole voxels of the preview grid (0.17 mm), so a 1.25 mm mesh wall
        # reads 1.19 (measured: the mesh wall at the band centre is 1.25). One voxel of slack.
        "desert": {"wall_slack_mm": 0.17},
    },
}

RANK = {"PASS": 0, "WARN": 1, "FAIL": 2}


def limit(design, key):
    return LIMITS["per_seed"].get(design, {}).get(key, LIMITS[key])


def worst(*verdicts):
    return max(verdicts or ("PASS",), key=lambda v: RANK[v])


def expected_bore(size):
    return 11.63 + 0.8128 * size


# ---------------------------------------------------------------------------------------------
# rules on one build
# ---------------------------------------------------------------------------------------------
def judge_build(design, info):
    """-> (verdict, list of problem strings) for one build_info() result"""
    if not info.get("ok", True) or info.get("error"):
        return "FAIL", ["build failed: %s" % info.get("error")]
    probs, v = [], "PASS"
    wall, floor = info.get("min_wall_mm"), info.get("min_wall_floor_mm")
    if wall is None or floor is None:
        probs.append("no min_wall_mm / min_wall_floor_mm in the info")
        v = worst(v, "WARN")
    elif wall < floor - limit(design, "wall_slack_mm") - 1e-9:
        probs.append("wall %.3f under floor %.2f (slack %.2f)" % (wall, floor, limit(design, "wall_slack_mm")))
        v = "FAIL"
    size = (info.get("controls") or {}).get("ring_size") or info.get("ring_size")
    bore = info.get("inner_diameter_mm")
    if size is not None and bore is not None and abs(bore - expected_bore(size)) > limit(design, "bore_tol_mm"):
        probs.append("bore %.3f mm, expected %.3f for size %g" % (bore, expected_bore(size), size))
        v = "FAIL"
    g = (info.get("weight_g") or {}).get("silver925")
    lo, hi = limit(design, "weight_g")
    if g is not None and not lo <= g <= hi:
        probs.append("silver weight %.2f g outside %g-%g" % (g, lo, hi))
        v = worst(v, "WARN")
    return v, probs


def watertight(design, path):
    """-> (verdict, numbers) for an exported STL"""
    import meshcmp
    d, _ = meshcmp.describe(meshcmp.load_stl(path))
    d.pop("_vol", None), d.pop("_area", None)
    if d["boundary_edges"] or d["volume_mm3"] <= 0:
        return "FAIL", d
    return ("PASS" if d["nonmanifold_edges"] == 0 else limit(design, "nonmanifold")), d


def export_to(design, vals, label, tag):
    path = os.path.join(S.CACHE, "%s_%s.stl" % (tag, label.replace(":", "_").replace("/", "_")))
    t0 = time.time()
    n = S.export_stl(design, vals, path)
    return path, n, time.time() - t0


# ---------------------------------------------------------------------------------------------
# check: rings around a base ring
# ---------------------------------------------------------------------------------------------
def variants(design, base_vals, quick=False):
    """[(name, vals, export?)]: the base ring, all-0 and all-100 controls, and ring sizes 3 and 16"""
    sp = S.spec_of(design)
    lo, hi = LIMITS["sizes"]

    def at(v, **kw):
        d = dict(base_vals)
        if "c" in kw:
            d.update((c, kw["c"]) for c in sp["controls"])
        if "size" in kw:
            d["ring_size"] = kw["size"]
        return d
    out = [("base", at(base_vals), True),
           ("all 0", at(base_vals, c=0), False),
           ("all 100", at(base_vals, c=100), False),
           ("base, size %g" % lo, at(base_vals, size=lo), False),
           ("base, size %g" % hi, at(base_vals, size=hi), False),
           ("all 100, size %g" % lo, at(base_vals, c=100, size=lo), not quick),
           ("all 0, size %g" % hi, at(base_vals, c=0, size=hi), False)]
    return out


def label_of(design, vals):
    sp = S.spec_of(design)
    return "%s:%s/%s/%g" % (design, "-".join(str(vals[c]) for c in sp["controls"]),
                            ".".join(str(vals[s]) for s in sp["seeds"]), vals["ring_size"])


def run_check(design, base_vals, quick=False, exports=True, log=print):
    """-> (verdict, rows); each row: name, ring, verdict, problems, numbers"""
    rows = []
    for name, vals, export in variants(design, base_vals, quick):
        label = label_of(design, vals)
        info = S.build_info(design, vals, label, client="studio-check")
        v, probs = judge_build(design, info)
        row = {"name": name, "ring": label, "build": v, "problems": probs,
               "wall": info.get("min_wall_mm"), "floor": info.get("min_wall_floor_mm"),
               "weight": (info.get("weight_g") or {}).get("silver925"), "ms": info.get("wall_ms")}
        if export and exports and v != "FAIL":
            try:
                path, _n, secs = export_to(design, vals, label, "check")
                wv, d = watertight(design, path)
                row.update(watertight=wv, export_s=round(secs, 1), boundary_edges=d["boundary_edges"],
                           nonmanifold_edges=d["nonmanifold_edges"])
                if wv != "PASS":
                    probs.append("export: %d open (boundary) edges, %d non-manifold edges"
                                 % (d["boundary_edges"], d["nonmanifold_edges"]))
                v = worst(v, wv)
            except Exception as e:           # noqa: BLE001 - any export failure is a FAIL row
                probs.append("export failed: %s" % e)
                v = "FAIL"
        row["verdict"] = v
        rows.append(row)
        log("%-5s %-18s %s  wall %s/%s  %sg  %sms%s%s" % (
            v, name, label, row["wall"], row["floor"], row["weight"], row["ms"],
            "  watertight %s (%ss export)" % (row["watertight"], row["export_s"]) if "watertight" in row else "",
            ("  <- " + "; ".join(probs)) if probs else ""))
    return worst(*[r["verdict"] for r in rows]), rows


def all_designs():
    body = json.loads(S.http("/params")[0])
    return [d["name"] for d in body.get("designs", []) if d.get("available")], \
        [(d["name"], d.get("error")) for d in body.get("designs", []) if not d.get("available")]


def cmd_check(a):
    names, broken = all_designs()
    verdicts = []
    for name, err in broken:
        print("FAIL  %s unavailable: %s" % (name, err))
        verdicts.append("FAIL")
    for d in (a.design or names):
        if d not in names:
            if d not in dict(broken):
                print("FAIL  unknown design %s (available: %s)" % (d, ", ".join(names)))
                verdicts.append("FAIL")
            continue
        _d, vals, _l = S.parse_ring([d])
        t0 = time.time()
        v, _rows = run_check(d, vals, quick=a.quick, exports=not a.no_export)
        print("== %s %s (%.0f s)\n" % (d, v, time.time() - t0))
        verdicts.append(v)
    final = worst(*verdicts)
    print("check:", final)
    if final == "FAIL":
        sys.exit(1)


# ---------------------------------------------------------------------------------------------
# site sync: index.html META against the seed's CONTROLS and map_controls()
# ---------------------------------------------------------------------------------------------
def meta_block(html, design):
    """the text of META.<design> in index.html, or None"""
    m = re.search(r"const META = \{(.*?)\n\};", html, re.S)
    if not m:
        return None
    body = m.group(1)
    starts = [(x.group(1), x.start()) for x in re.finditer(r"^ (\w+): \{", body, re.M)]
    for i, (name, st) in enumerate(starts):
        if name == design:
            return body[st: starts[i + 1][1] if i + 1 < len(starts) else len(body)]
    return None


def seed_source(design):
    d = os.path.join(S.ROOT, "seeds", design)
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".py"):
            txt = open(os.path.join(d, f), encoding="utf-8").read()
            if "def map_controls" in txt:
                return f, txt
    return None, ""


def function_source(txt, name):
    m = re.search(r"^def %s\(.*?(?=^\S)" % name, txt, re.S | re.M)
    return m.group(0) if m else ""


def site_sync(design):
    """-> (verdict, lines). Names and order are checked exactly; readout numbers only by pattern."""
    lines, v = [], "PASS"
    html = open(os.path.join(S.ROOT, "index.html"), encoding="utf-8").read()
    controls = S.spec_of(design)["controls"]
    block = meta_block(html, design)
    if block is None:
        return "FAIL", ["index.html has no META.%s: the page shows generic labels and no readouts" % design]
    keys = re.findall(r"^  (\w+):\s*\{", block, re.M)
    if keys == list(controls):
        lines.append("META.%s keys match the seed's CONTROLS, in order: %s" % (design, ", ".join(keys)))
    else:
        v = "FAIL"
        lines.append("META.%s keys %s differ from the seed's CONTROLS %s" % (design, keys, list(controls)))
    fname, src = seed_source(design)
    mc = function_source(src, "map_controls")
    if not mc:
        return worst(v, "WARN"), lines + ["map_controls() not found under seeds/%s/" % design]
    norm = lambda t: re.sub(r"\s+", "", t)                       # noqa: E731
    mcn = norm(mc)
    for k in keys:
        m = re.search(r"^  %s:\s*\{(.*?)(?=^  \w+:\s*\{|\Z)" % k, block, re.S | re.M)
        word = m.group(1) if m else ""
        # linear readouts written as (a + b * t): look for the same a and b on this control in map_controls
        pairs = re.findall(r"\(\s*([\d.]+)\s*\+\s*([\d.]+)\s*\*\s*\(?\s*(?:t|mass\s*/\s*50)\b", word)
        if not pairs:
            lines.append("`%s`: readout has no linear number to check (text or a curve); not checked" % k)
            continue
        code_pairs = [(float(x), float(y)) for x, y in re.findall(r"([\d.]+)\+([\d.]+)\*t\[[\"']%s[\"']\]" % k, mcn)]
        any_pairs = [(float(x), float(y)) for x, y in re.findall(r"([\d.]+)\+([\d.]+)\*", mcn)]
        for a_, b_ in pairs:
            want = [(float(a_), float(b_)), (float(a_) / 100, float(b_) / 100)]     # also as a percentage
            same = lambda ps: any(abs(p[0] - w[0]) < 1e-9 and abs(p[1] - w[1]) < 1e-9 for p in ps for w in want)  # noqa: E731
            if same(code_pairs):
                lines.append("`%s`: readout (%s + %s*t) matches %s map_controls() on t[\"%s\"]" % (k, a_, b_, fname, k))
            elif same(any_pairs):
                lines.append("`%s`: readout (%s + %s*t) found in %s map_controls(), not directly on t[\"%s\"] "
                             "(a derived value); likely fine" % (k, a_, b_, fname, k))
            else:
                v = worst(v, "WARN")
                lines.append("`%s`: readout (%s + %s*t) NOT found in %s map_controls(): possible drift"
                             % (k, a_, b_, fname))
        extra = re.findall(r"\*\s*([\d.]+)\)\.toFixed", word)
        for e in extra:
            lines.append("`%s`: readout also multiplies by a fixed %s that map_controls() does not show; "
                         "check by hand that it is still right" % (k, e))
    lines.append("Not checkable by script: whether each readout's words match what the control does, "
                 "and readouts that are curves or text.")
    return v, lines


# ---------------------------------------------------------------------------------------------
# LOOK.md: best views per control
# ---------------------------------------------------------------------------------------------
DEFAULT_SWEEP_VIEWS = "detail,under"


def look_views(design, controls):
    """{control: "view,view"} from the `best views` column of seeds/<design>/LOOK.md; fallback detail,under"""
    out = dict((c, DEFAULT_SWEEP_VIEWS) for c in controls)
    p = os.path.join(S.ROOT, "seeds", design, "LOOK.md")
    if not os.path.isfile(p):
        return out, False
    for line in open(p, encoding="utf-8"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] in out:
            # the first backticked group is the best view list ("`under`, `front` (...)" -> under)
            first = re.search(r"`([a-z0-9,/.@ -]+)`", cells[-1])
            views = [v.strip() for v in first.group(1).split(",") if v.strip()] if first else []
            if views:
                out[cells[0]] = ",".join(views[:3])
    return out, True


# ---------------------------------------------------------------------------------------------
# review
# ---------------------------------------------------------------------------------------------
def cmd_review(a):
    rings = S.split_rings(a.ring)
    if len(rings) != 1:
        sys.exit("review takes one ring, e.g. review rock cuts=80  or  review rock:50-59-84-17-51/0.3.0.0.0/8.5")
    design, vals, label = rings[0]
    sp = S.spec_of(design)
    out = os.path.abspath(a.out or os.path.join(S.CACHE, "review", "%s_%s" % (design, time.strftime("%m%d_%H%M%S"))))
    os.makedirs(out, exist_ok=True)
    t_start = time.time()
    sec = []                         # (title, verdict, markdown body)
    log = lambda *x: print(*x, file=sys.stderr)          # noqa: E731

    # 1 numbers
    log("review: numbers")
    info = S.build_info(design, vals, label, client="studio-review")
    v, probs = judge_build(design, info)
    keep = ("weight_g", "min_wall_mm", "min_wall_floor_mm", "max_wall_mm", "band_width_mm", "inner_diameter_mm",
            "volume_cm3", "faces", "mesh_bytes", "casting_fixes", "governor", "version", "wall_ms", "cached")
    body = "```json\n%s\n```\n" % json.dumps(dict((k, info[k]) for k in keep if k in info), indent=1)
    body += "".join("* %s\n" % p for p in probs)
    sec.append(("Build numbers", v, body))

    # 2 castability around this ring (export watertightness comes from section 5's export)
    log("review: castability (extremes and sizes)")
    cv, rows = run_check(design, vals, exports=False, log=log)
    body = "| case | ring | wall / floor | silver g | ms | verdict |\n|---|---|---|---|---|---|\n"
    body += "".join("| %s | `%s` | %s / %s | %s | %s | %s%s |\n" % (
        r["name"], r["ring"], r["wall"], r["floor"], r["weight"], r["ms"], r["verdict"],
        (": " + "; ".join(r["problems"])) if r["problems"] else "") for r in rows)
    body += "\nWall slack for %s: %.2f mm (see LIMITS in studio/review.py).\n" % (design, limit(design, "wall_slack_mm"))
    sec.append(("Castability: extremes and ring sizes %g and %g" % LIMITS["sizes"], cv, body))

    # 3 sheets
    sheets = []
    if a.no_shots:
        sec.append(("Sheets", "WARN", "Skipped (--no-shots). Nobody has looked at this ring.\n"))
    else:
        views, from_look = look_views(design, sp["controls"])
        body, sv = "", "PASS"
        try:
            log("review: view sheet")
            p, _ = S.render_sheet([rings[0]], a.views, a.size, os.path.join(out, "ring.png"))
            sheets.append(p)
            body += "* `ring.png`: %s at %d px, views %s\n" % (label, a.size, a.views)
            for c in sp["controls"]:
                log("review: sweep", c)
                rr = [S.parse_ring([label] + ["%s=%d" % (c, x)]) for x in (0, 50, 100)]
                p, _ = S.render_sheet(rr, views[c], a.size, os.path.join(out, "sweep_%s.png" % c))
                sheets.append(p)
                body += "* `sweep_%s.png`: %s at 0, 50, 100 (others as this ring), views %s\n" % (c, c, views[c])
        except Exception as e:          # noqa: BLE001
            sv = "FAIL"
            body += "* rendering failed: %s\n" % str(e)[:600]
        body += "\nViews per control come from %s. The look is not judged by script.\n" % (
            "seeds/%s/LOOK.md" % design if from_look else "the default `%s` (no LOOK.md)" % DEFAULT_SWEEP_VIEWS)
        sec.append(("Sheets", sv, body))

    # 4 site sync
    log("review: site sync")
    yv, lines = site_sync(design)
    sec.append(("Site sync: index.html META vs the seed", yv, "".join("* %s\n" % l for l in lines)))

    # 5 bench (restarts the private server: last, after everything that uses its caches)
    log("review: bench (%d cold runs and one export)" % a.runs)
    bv, body = "PASS", ""
    stl = None
    try:
        row = S.bench_ring(design, vals, a.runs, export=False)
        stl, nbytes, secs = export_to(design, vals, label, "review")
        row.update(export_s=round(secs, 1), stl_mb=round(nbytes / 1e6, 1), stl_triangles=(nbytes - 84) // 50)
        rss = S.tree_rss_kb(json.load(open(S.STATE))["pid"])
        if rss:
            row["peak_rss_mb"] = max(row.get("peak_rss_mb", 0), round(rss / 1024))
        rules = [("live_ms_median", "live_ms", 1), ("export_s", "export_s", 1), ("stl_mb", "stl_mb", 1),
                 ("peak_rss_mb", "rss_mb", 1)]
        notes = []
        for key, lim, _ in rules:
            if key not in row:
                continue
            w, f = limit(design, lim)
            if row[key] > f:
                bv = worst(bv, "FAIL")
                notes.append("%s %s over %s" % (key, row[key], f))
            elif row[key] > w:
                bv = worst(bv, "WARN")
                notes.append("%s %s over %s" % (key, row[key], w))
        body = "```json\n%s\n```\n" % json.dumps(row, indent=1)
        body += "".join("* %s\n" % n for n in notes)
        if design == "rock" and "pypy" not in str(row.get("server_python")):
            body += ("\nThe server here runs on `%s`; the live site runs rock on PyPy, so rock's live time is "
                     "slower here than on the site.\n" % row.get("server_python"))
    except Exception as e:              # noqa: BLE001
        bv, body = "FAIL", "bench or export failed: %s\n" % e
    sec.append(("Speed and size", bv, body))

    # 6 production export: watertight
    if stl:
        wv, d = watertight(design, stl)
        sec.append(("Export watertight", wv, "```json\n%s\n```\n%s" % (json.dumps(d), (
            "Closed (no open edges), but %d edges are shared by more than two faces: places where two parts of "
            "the ring touch along a line. Most slicers repair this; a pinch can also be a weak spot.\n"
            % d["nonmanifold_edges"]) if d["nonmanifold_edges"] and not d["boundary_edges"] else "")))
    else:
        sec.append(("Export watertight", "FAIL", "no export\n"))

    # 7 compare
    if a.before:
        import meshcmp
        try:
            words = a.before.split()
            before = S.side_to_stl(words, "A")
            r = meshcmp.compare(before, stl or S.side_to_stl([label], "B"))
            cv2 = "PASS" if r["verdict"] == "same form" else "WARN"
            body = ("Verdict: **%s** (p95 %.4f / %.4f mm, volume %+.3f %%, tol %.3f mm). "
                    "WARN means the form changed: fine if that was the point.\n\n```json\n%s\n```\n" % (
                        r["verdict"], r["dist_a_to_b_mm"]["p95"], r["dist_b_to_a_mm"]["p95"], r["volume_diff_pct"],
                        r["tol_mm"], json.dumps({k: r[k] for k in ("volume_diff_pct", "area_diff_pct", "dist_a_to_b_mm",
                                                                    "dist_b_to_a_mm")})))
        except SystemExit as e:
            cv2, body = "FAIL", "compare failed: %s\n" % e
        except Exception as e:          # noqa: BLE001
            cv2, body = "FAIL", "compare failed: %s\n" % e
        sec.append(("Compare with %s" % a.before, cv2, body))

    final = worst(*[s[1] for s in sec])
    md = ["# Review: `%s`" % label, "",
          "Scripted, no model. %s, %.0f s. Overall: **%s**" % (time.strftime("%Y-%m-%d %H:%M"), time.time() - t_start, final),
          "", "| section | result |", "|---|---|"]
    md += ["| %s | %s |" % (t, v) for t, v, _ in sec]
    md.append("")
    for t, v, b in sec:
        md += ["## %s" % t, "", b.rstrip(), "", "**%s**" % v, ""]
    md.append("Re-run: `python studio/studio.py review %s%s`" % (label, (" --before " + a.before) if a.before else ""))
    open(os.path.join(out, "report.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    json.dump({"ring": label, "verdict": final, "sections": [{"title": t, "verdict": v} for t, v, _ in sec],
               "sheets": [os.path.basename(p) for p in sheets]},
              open(os.path.join(out, "report.json"), "w"), indent=1)
    print(os.path.join(out, "report.md"))
    print("review:", final, " ".join("%s=%s" % (t.split(":")[0].split(" ")[0].lower(), v) for t, v, _ in sec))
