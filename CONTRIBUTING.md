# Contributing

Contributions, bug reports, and feature suggestions are welcome.

## Local Development

1. Copy `.env.example` to `.env` and start the stack with `docker compose up -d --build`.
2. Backend changes in `app/main.py` can be syntax-checked with `python3 -m py_compile app/main.py`.
3. Whenever modifying frontend assets (`app/static/*` or `app/templates/*`), increment `CACHE_NAME` in `app/static/sw.js` so installed PWAs refresh their cache cleanly.
4. Never commit `.env`, `data/`, `*.db`, or user-uploaded photos.
