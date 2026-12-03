# Trace — Reverse Image Search

A self-contained reverse-image-search engine with two complementary powers:

1. **Local "deep" search** — perceptual hashing (aHash + dHash + pHash) finds exact
   duplicates, near-duplicates and visually similar images inside *your own* indexed
   library, with a per-match similarity score and duplicate clustering. No external
   APIs, no cloud, fully private.
2. **Web "deep" search** — one click launches the query image against every major
   reverse-image engine: Google Lens, Bing Visual Search, TinEye, Yandex, Baidu.

## Run

```bash
cd reverse-image-search
pip install -r requirements.txt
python app.py
# open http://localhost:5000
```

The app binds to `0.0.0.0:5000`.

## CLI

Search an image against the indexed library, list duplicates, or bulk-index a folder — all from the terminal:

```bash
python app.py --index-folder /path/to/photos   # recursively index a whole directory
python app.py --search path/to/query.jpg        # rank library matches in the terminal
python app.py --duplicates                      # print duplicate / near-duplicate clusters
```

The web app always binds to `0.0.0.0:5000`.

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

## How it works

- Every indexed image is resized and reduced to three compact perceptual hashes.
- A query image is hashed the same way; matches are ranked by the best Hamming-distance
  similarity across the three hashes (aHash = average, dHash = gradient, pHash = DCT).
- "Duplicates" clusters the library with union-find at a ≥97% similarity threshold.

## API

| Method | Endpoint            | Purpose                                  |
|--------|---------------------|------------------------------------------|
| POST   | `/api/index`        | add an image to the library              |
| POST   | `/api/search`       | find similar images in the library       |
| GET    | `/api/items`        | list indexed images                      |
| GET    | `/api/duplicates`   | cluster duplicates / near-duplicates     |
| DELETE | `/api/item/<id>`    | remove an image                          |
| POST   | `/api/clear`        | clear the library                        |
| GET    | `/api/engines`      | list reverse-search engines              |

Data lives in `data/` (uploads, db, thumbnails, index.json).

## Screenshots

Run the app (`python app.py`), open http://localhost:5000, and capture:

| Home (Search) | Library | Duplicates |
|---|---|---|
| ![Home](docs/screenshot-home.png) | ![Library](docs/screenshot-library.png) | ![Duplicates](docs/screenshot-duplicates.png) |

> Tip: drop your screenshots into a `docs/` folder with those filenames and they will render here automatically.

## License

MIT — see [LICENSE](LICENSE).
