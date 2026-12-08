# Deck workflow

The fast loop.

1. Edit `slides/deck.html`.
2. Look at it.
   * Local: `python server.py`, open http://localhost:8000/slides/ (add `?grid` for all slides).
   * Or the live URL: `https://<site>/slides/`. Run `ring-url` on the server if the address changed.
3. Check with a headless screenshot if you can. Playwright with `channel: 'msedge'` worked on this Windows laptop. Use a 1920x1080 viewport. Shoot `?grid` for an overview, then single slides.
4. Publish: `git add slides` then commit and `git push origin main`.
   * Commit email: the repo's local git config uses the GitHub noreply address. Pushes with a private email are rejected. Do not change it.
5. Verify the deploy: `gh run list --limit 3`. Wait for "Deploy to server" to pass.
6. Open the live `/slides/` URL and check the change. Slide 03 needs the live phone to answer, or the video fallback.

Notes
* File names: underscores, no spaces.
* Video under about 5 MB.
* Never add `slides/source/`. Business plans go in `docs/plans/`.
