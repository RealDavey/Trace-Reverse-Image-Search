# Trace — Reverse Image Search

[![CI](https://github.com/YOUR-USERNAME/trace-reverse-image-search/actions/workflows/ci.yml/badge.svg)](https://github.com/YOUR-USERNAME/trace-reverse-image-search/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-6366f1.svg)](https://www.python.org/)
[![PWA Ready](https://img.shields.io/badge/PWA-Android%20%26%20Desktop-16a34a.svg)](static/manifest.webmanifest)
[![License: MIT](https://img.shields.io/badge/License-MIT-a78bfa.svg)](LICENSE)

> *After pushing to GitHub, replace `YOUR-USERNAME` in the CI badge URL above with your GitHub username so the live build status renders.*

A self-contained reverse-image-search engine with two complementary powers:

1. **Local "deep" search** — perceptual hashing (aHash + dHash + pHash) finds exact
   duplicates, near-duplicates and visually similar images inside *your own* indexed
   library, with a per-match similarity score and duplicate clustering. No external
   APIs, no cloud, fully private.
2. **Web "deep" search** — one click launches the query image against every major
   reverse-image engine: Google Lens, Bing Visual Search, TinEye, Yandex, Baidu.

## Screenshots

| Home (Search) | Library | Duplicates |
|---|---|---|
| ![Home](docs/screenshot-home.png) | ![Library](docs/screenshot-library.png) | ![Duplicates](docs/screenshot-duplicates.png) |

## Run

```bash
cd reverse-image-search
pip install -r requirements.txt
python app.py
# open http://localhost:5000
```

The app binds to `0.0.0.0:5000`. Set `TRACE_DATA_DIR=/custom/path` to store indexed data outside `./data`.

## Android "Add to Home Screen" (PWA)

Trace ships with a Web App Manifest (`/manifest.webmanifest`), adaptive maskable icons (`192×192` & `512×512`), and a network-first service worker (`/sw.js`):

1. Open Trace in **Chrome on Android** (over `localhost` or HTTPS).
2. Tap the browser menu (**⋮**) → **Add to Home screen** / **Install app**.
3. Trace launches full-screen in `standalone` mode without browser chrome.

## CLI

Search an image against the indexed library, list duplicates, or bulk-index a folder — all from the terminal:

```bash
python app.py --index-folder /path/to/photos   # recursively index a whole directory
python app.py --search path/to/query.jpg        # rank library matches in the terminal
python app.py --duplicates                      # print duplicate / near-duplicate clusters
```

## Features

- **Perceptual hashing** (aHash + dHash + pHash) for content-based similarity that
  survives resizing, re-compression, watermarks and color shifts.
- **EXIF extraction** — camera make/model, software, capture date and GPS coordinates
  are read from each indexed image and shown on every result card.
- **Folder bulk-indexing** — point the Library tab (or the CLI) at a directory and
  recursively index every image in it.
- **Duplicate clustering** — union-find groups at ≥97% similarity.
- **Web "deep" search** — one click launches the query on Google Lens, Bing, TinEye,
  Yandex and Baidu.
- **Installable PWA** — standalone Android & desktop app experience via Web App Manifest + service worker.

## Tests

Run the automated test suite (perceptual hashing, EXIF/GPS, API endpoints, PWA manifest/service worker, and CLI):

```bash
pip install pytest
pytest -v
```

GitHub Actions (`.github/workflows/ci.yml`) runs the full suite across Python 3.11, 3.12, and 3.13 on every push and pull request.

## API

| Method | Endpoint                | Purpose                                  |
|--------|-------------------------|------------------------------------------|
| POST   | `/api/index`            | add an image to the library              |
| POST   | `/api/index-folder`     | recursively index a server-side folder   |
| POST   | `/api/search`           | find similar images in the library       |
| GET    | `/api/items`            | list indexed images                      |
| GET    | `/api/duplicates`       | cluster duplicates / near-duplicates     |
| DELETE | `/api/item/<id>`        | remove an image                          |
| POST   | `/api/clear`            | clear the library                        |
| GET    | `/api/engines`          | list reverse-search engines              |
| GET    | `/manifest.webmanifest` | PWA manifest                             |
| GET    | `/sw.js`                | PWA service worker                       |

Data lives in `data/` (uploads, db, thumbnails, index.json).

## License

MIT — see [LICENSE](LICENSE).
