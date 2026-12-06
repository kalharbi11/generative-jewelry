// Headless screenshots of the real site viewer (index.html), as one contact sheet.
// Called by studio.py:  node shot.js '<json job>'
// job = { base, specs:[{label, hash}], views:[names], cell:px, out:path, wait:ms }
const path = require('path');
const fs = require('fs');
let chromium;
try { ({ chromium } = require('playwright')); }
catch (e) { ({ chromium } = require(path.join(__dirname, 'node_modules', 'playwright'))); }

const THREE_DIR = path.join(__dirname, 'node_modules', 'three');
// view name -> [camera direction, distance factor (1 = the site's default framing)]
const VIEWS = {
  hero:   [[2.6, 1.7, 3.9], 1],
  front:  [[0, 0.02, 1], 1],
  back:   [[0, 0.02, -1], 1],
  left:   [[-1, 0.02, 0], 1],
  right:  [[1, 0.02, 0], 1],
  top:    [[0, 1, 0.001], 1],
  under:  [[0, -1, 0.001], 1],
  low:    [[2.6, -1.2, 3.9], 1],
  rear:   [[-2.6, 1.7, -3.9], 1],
  detail: [[1.6, 2.2, 3.4], 0.5, 0.7],     // third number: aim this far up the ring (0 = centre, 1 = top)
  macro:  [[0.8, 2.6, 2.4], 0.3, 0.85],
  crown:  [[0, 0.9, 1], 0.5, 0.75],
};

(async () => {
  const job = JSON.parse(process.argv[2]);
  // a view is a name (hero, top, ...) or a direction x/y/z (slashes, so a comma list of views still
  // works); either may end in @k, the distance factor (1 = the site's framing, 0.5 = twice as close)
  const views = job.views.map(v => {
    const [base, at] = v.split('@');
    const k = at === undefined ? null : +at;
    if (k !== null && !(k > 0)) throw new Error('bad distance in view "' + v + '" (want @ a number > 0)');
    if (VIEWS[base]) return { name: v, dir: VIEWS[base][0], k: k || VIEWS[base][1], up: VIEWS[base][2] || 0 };
    const m = /^(-?[\d.]+)[\/,](-?[\d.]+)[\/,](-?[\d.]+)$/.exec(base);
    if (!m || (+m[1] === 0 && +m[2] === 0 && +m[3] === 0))
      throw new Error('unknown view "' + v + '". Views: ' + Object.keys(VIEWS).join(', ') + ', or x/y/z, each optionally @dist');
    return { name: v, dir: [+m[1], +m[2], +m[3]], k: k || 1, up: 0 };
  });
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader',
    '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 });
  await ctx.route(/cdn\.jsdelivr\.net\/npm\/three@[^/]+\//, route => {
    const rel = route.request().url().replace(/^.*\/npm\/three@[^/]+\//, '').split('?')[0];
    const f = path.join(THREE_DIR, rel);
    if (!fs.existsSync(f)) return route.fulfill({ status: 404, body: 'missing ' + rel });
    route.fulfill({ status: 200, contentType: 'text/javascript', body: fs.readFileSync(f) });
  });
  await ctx.route(/fonts\.(googleapis|gstatic)\.com/, r => r.abort());
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  const rows = [];
  for (const spec of job.specs) {
    await page.goto('about:blank');
    await page.goto(job.base + '/' + spec.hash);
    try {
      await page.waitForFunction(() => {
        const v = window.__viewer; if (!v) return false;
        const s = v.state(); return s.ready && !s.busy && !s.dirty && s.info;
      }, null, { timeout: job.wait || 180000 });
    } catch (e) {
      const txt = await page.evaluate(() => document.body.innerText.slice(0, 400)).catch(() => '');
      throw new Error('ring did not finish for ' + spec.label + '. ' + errors.join(' | ') + ' page: ' + txt);
    }
    const info = await page.evaluate(() => window.__viewer.state().info);
    const shots = [];
    for (const v of views) {
      shots.push(await page.evaluate(async ({ dir, k, up, cell }) => {
        const { THREE, camera, controls, renderer, scene, geom } = window.__viewer;
        controls.autoRotate = false; controls.enableDamping = false;
        const r = geom.boundingSphere.radius, c = geom.boundingSphere.center;
        controls.minDistance = 0; controls.maxDistance = Infinity;
        const d = new THREE.Vector3(dir[0], dir[1], dir[2]).normalize().multiplyScalar(r * 5.9 * k);
        controls.target.set(0, r * up, 0);
        camera.position.copy(d).add(controls.target);
        controls.update();
        await new Promise(res => requestAnimationFrame(() => requestAnimationFrame(res)));
        const src = renderer.domElement, s = Math.min(src.width, src.height);
        const cv = document.createElement('canvas'); cv.width = cv.height = cell;
        const g = cv.getContext('2d');
        g.fillStyle = getComputedStyle(document.body).backgroundColor || '#fff';
        g.fillRect(0, 0, cell, cell);
        g.drawImage(src, (src.width - s) / 2, (src.height - s) / 2, s, s, 0, 0, cell, cell);
        return cv.toDataURL('image/png');
      }, { dir: v.dir, k: v.k, up: v.up, cell: job.cell }));
    }
    rows.push({ label: spec.label, shots, info });
  }
  // contact sheet: per ring, a label line (ring code, full width), then one cell per view with its
  // name in the cell's top-left corner, so long codes never run into the view names
  const sheet = await page.evaluate(async ({ rows, names, cell }) => {
    const pad = 18, W = Math.max(names.length * cell, 1), H = rows.length * (cell + pad);
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const g = cv.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, W, H);
    g.textBaseline = 'middle';
    for (let i = 0; i < rows.length; i++) {
      const y0 = i * (cell + pad);
      g.font = '12px monospace'; g.fillStyle = '#111';
      g.fillText(rows[i].label, 6, y0 + pad / 2, W - 12);
      for (let j = 0; j < names.length; j++) {
        const img = new Image(); img.src = rows[i].shots[j]; await img.decode();
        g.drawImage(img, j * cell, y0 + pad);
        g.font = '11px monospace';
        const tw = Math.min(g.measureText(names[j]).width, cell - 8);
        g.fillStyle = 'rgba(255,255,255,0.8)'; g.fillRect(j * cell + 2, y0 + pad + 2, tw + 6, 15);
        g.fillStyle = '#111'; g.fillText(names[j], j * cell + 5, y0 + pad + 10, cell - 8);
        if (j) { g.fillStyle = '#ddd'; g.fillRect(j * cell, y0 + pad, 1, cell); }
      }
    }
    return cv.toDataURL('image/png');
  }, { rows, names: views.map(v => v.name), cell: job.cell });
  fs.writeFileSync(job.out, Buffer.from(sheet.split(',')[1], 'base64'));
  await browser.close();
  console.log(JSON.stringify({ out: job.out, rows: rows.map(r => ({ label: r.label, info: r.info })) }));
})().catch(e => { console.error(String(e && e.message || e)); process.exit(1); });
