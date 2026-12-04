# Trace — Reverse Image Search

[![CI](https://github.com/RealDavey/Trace-Reverse-Image-Search/actions/workflows/ci.yml/badge.svg)](https://github.com/RealDavey/Trace-Reverse-Image-Search/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-6366f1.svg)](https://www.python.org/)
[![PWA Ready](https://img.shields.io/badge/PWA-Android%20%26%20Desktop-16a34a.svg)](static/manifest.webmanifest)
[![License: MIT](https://img.shields.io/badge/License-MIT-a78bfa.svg)](LICENSE)

A self-contained reverse-image-search engine with two complementary powers:

1. **Local "deep" search** — a three-signal fusion runs entirely on-device:
   perceptual hashes (aHash + dHash + pHash) for structure, a 16×16 HSV color
   histogram for palette, and **ORB local feature matching with RANSAC
   verification** for geometry. The combination finds exact duplicates,
   near-duplicates, *heavy crops*, recompressed copies and visually similar
   images inside *your own* indexed library — with a per-match score breakdown
   (structure / color / local) and duplicate clustering. No external APIs,
   no cloud, fully private.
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

- **Deep local search stack** — every query fuses three independent signals,
  all computed on your machine:
  1. **Structure** — aHash + dHash + pHash perceptual hashes (survive resizing,
     re-compression and color shifts);
  2. **Color** — 16×16 joint hue/saturation histogram intersection
     (lighting-insensitive);
  3. **Local geometry** — ORB keypoints + binary descriptors with ratio-test
     filtering and RANSAC homography verification, which is what makes
     *cropped / watermarked / partially edited* images still match their source.
- **Score breakdown on every match** — `structure`, `color` and `local`
  percentages alongside the fused score, so you can see *why* images matched.
- **EXIF extraction** — camera make/model, software, capture date and GPS coordinates
  are read from each indexed image and shown on every result card.
- **Folder bulk-indexing** — point the Library tab (or the CLI) at a directory and
  recursively index every image in it.
- **Duplicate clustering** — union-find groups at ≥97% similarity.
- **Web "deep" search** — one click launches the query on Google Lens, Bing, TinEye,
  Yandex and Baidu.
- **Installable PWA** — standalone Android & desktop app experience via Web App Manifest + service worker.

## Tests

Run the automated test suite (perceptual hashing, color histograms, ORB crop
matching, score fusion, EXIF/GPS, API endpoints, PWA manifest/service worker,
and CLI):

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
