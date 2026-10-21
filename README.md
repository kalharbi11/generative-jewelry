# generative-jewelry

## Rock field (class demo)

A second app that lives on the same server and the same address:

    https://<site>/rockfield/                 the rock field page (public)
    https://<site>/rockfield/?studio=<key>    same, with STL export (keep private)

Files (top folder, next to `server.py`): `rock_field.py`, `cnc_relief.py`,
`rockfield_server.py`, `rockfield.html`. `server.py` starts `rockfield_server.py`
by itself on regular `python3` (numpy, installed by `setup.sh`) on port 8010
and passes `/rockfield/...` through to it. Nothing to install or start by hand:
push to GitHub and the auto-update restarts the server within a minute.

To keep a 1 GB server safe, the live view is capped at 1.5 million voxels and
exports at 4 million (a finer `res` is made coarser and the status line says
so). Change with `FIELD_MAX_VOXELS` / `FIELD_MAX_EXPORT_VOXELS` in
`/etc/ring.env`; `FIELD=0` turns the app off.

Run it alone on your own computer (no limits):

    FIELD_MAX_VOXELS=0 FIELD_MAX_EXPORT_VOXELS=0 python rockfield_server.py
    # then open http://localhost:8010

