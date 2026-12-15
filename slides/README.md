# Slides

The owner's presentation deck. One HTML file, `deck.html`, a 1920x1080 stage scaled to the window.

## View
* Own address: a second quick tunnel opens the deck at its bare address. On the server, `ring-url slides` prints it (it also shows in the deploy Action log).
* Live: `https://<site>/slides/` opens `deck.html`. The site address is a Cloudflare quick tunnel. It can change when the server restarts. On the server, `ring-url` prints it.
* Local: `python server.py`, then http://localhost:8000/slides/. Plain python works, but each ring change takes 5 to 9 s. PyPy is faster.
* Full business plan (32 slides): `/slides/business_plan.html`, or its own address (third quick tunnel): `ring-url plan` on the server. Map: `BUSINESS_PLAN_MAP.md`.
* From disk: open `slides/deck.html` in a browser. The live phone cannot load, so the deck plays `media/ring_demo.webm` instead.
* `?grid` in the URL starts in grid view.

## Keys
* Arrows, space, PageUp, PageDown: move. Home, End: first, last.
* `g`: grid overview. `f`: fullscreen.
* `i`: lets you touch the live phone.
* `l`: toggle live phone or recorded video.

## Edit and publish
1. Edit `deck.html`. Put images and video in `media/`. Put visual references in `refs/`.
2. Check locally or with a headless screenshot (see `WORKFLOW.md`).
3. Commit and push to `main` (repo kalharbi11/generative-jewelry, public). A GitHub Action runs `ring-update` on the Vultr server.
4. Open the live `/slides/` URL and check.

## The phone on slide 03 "The product"
* `.phone` holds an iframe of `/?demo=1`, the site's self-playing demo. Add `&pace=1.5` to speed it up.
* The deck sends `ring:play` and `ring:pause` postMessages to it.
* If the site does not answer (deck opened from disk), it shows `media/ring_demo.webm`.

## Rules
* File names use underscores only, no spaces. CI rejects spaces.
* The repo is public. No secrets. The business plans are in `docs/plans/`. `slides/source/` stays gitignored and is not served.
* Keep big files out. Video under about 5 MB.
* The deck needs only `deck.html` and `media/`.
* This folder is independent from the rest of the repo. See `CLAUDE.md`.
