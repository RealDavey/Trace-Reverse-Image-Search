#!/usr/bin/env python3
"""
Trace - A powerful reverse image search engine.

Two complementary capabilities:
  1. LOCAL "deep" search  -> perceptual hashing (aHash + dHash + pHash) finds
     exact duplicates, near-duplicates and visually similar images inside your
     own indexed library, with a similarity score and duplicate clustering.
     Extracts EXIF metadata (camera, date, GPS) for each indexed image.
  2. WEB "deep" search    -> one-click launch of the query image against every
     major reverse-image engine (Google Lens, Bing, TinEye, Yandex, Baidu).

Pure-Python, no external vision APIs required for the local search.
Also ships a CLI:  python app.py --search img.jpg | --index-folder DIR | --duplicates
"""

import os
import io
import sys
import json
import math
import time
import argparse
import hashlib
import socket
import ipaddress
import threading
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone

from flask import (
    Flask, request, jsonify, send_from_directory, send_file,
    render_template, abort
)
from PIL import Image
import numpy as np

try:  # OpenCV powers deep local matching (ORB features) — optional at runtime
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

_cv2_local = threading.local()

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
BASE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE, "static")
ALLOWED = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif",
           ".tif", ".tiff")

DATA = UPLOAD = DB = THUMB = INDEX = ""


def set_data_dir(path):
    global DATA, UPLOAD, DB, THUMB, INDEX, FEATURES
    DATA = os.path.abspath(path)
    UPLOAD = os.path.join(DATA, "uploads")
    DB = os.path.join(DATA, "db")
    THUMB = os.path.join(DATA, "thumbnails")
    INDEX = os.path.join(DATA, "index.json")
    FEATURES = os.path.join(DATA, "features")
    for d in (DATA, UPLOAD, DB, THUMB, FEATURES):
        os.makedirs(d, exist_ok=True)


set_data_dir(os.environ.get("TRACE_DATA_DIR") or os.path.join(BASE, "data"))

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 64 MB uploads

# --------------------------------------------------------------------------- #
# Perceptual hashing
# --------------------------------------------------------------------------- #
def _bits_avg(img, size=8):
    img = img.convert("L").resize((size, size), Image.Resampling.LANCZOS)
    px = list(img.get_flattened_data())
    avg = sum(px) / len(px)
    return [1 if p >= avg else 0 for p in px]


def _bits_dhash(img, size=8):
    img = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(img.get_flattened_data())
    w = size + 1
    bits = []
    for r in range(size):
        for c in range(size):
            bits.append(1 if px[r * w + c] < px[r * w + c + 1] else 0)
    return bits


def _dct_1d(vec):
    n = len(vec)
    out = [0.0] * n
    for k in range(n):
        s = 0.0
        for i in range(n):
            s += vec[i] * math.cos(math.pi * (i + 0.5) * k / n)
        out[k] = s
    return out


def _bits_phash(img, size=8, factor=4):
    img_s = size * factor
    img = img.convert("L").resize((img_s, img_s), Image.Resampling.LANCZOS)
    px = list(img.get_flattened_data())
    rows = [px[r * img_s:(r + 1) * img_s] for r in range(img_s)]
    dct_rows = [_dct_1d(row) for row in rows]
    cols = [[dct_rows[r][c] for r in range(img_s)] for c in range(img_s)]
    dct_cols = [_dct_1d(col) for col in cols]
    dct = [[dct_cols[v][u] for v in range(img_s)] for u in range(img_s)]
    vals = []
    for i in range(size):
        for j in range(size):
            if i == 0 and j == 0:
                continue
            vals.append(dct[i][j])
    med = sorted(vals)[len(vals) // 2]
    bits = []
    for i in range(size):
        for j in range(size):
            bits.append(1 if dct[i][j] > med else 0)
    return bits


def bits_to_hex(bits):
    out = ""
    for i in range(0, len(bits), 4):
        nibble = bits[i:i + 4]
        while len(nibble) < 4:
            nibble.append(0)
        out += "%x" % int("".join(str(b) for b in nibble), 2)
    return out


def hex_to_bits(h):
    bits = []
    for ch in h:
        v = int(ch, 16)
        for i in (8, 4, 2, 1):
            bits.append(1 if v & i else 0)
    return bits


def hamming(a_hex, b_hex):
    a = hex_to_bits(a_hex)
    b = hex_to_bits(b_hex)
    return sum(1 for x, y in zip(a, b) if x != y)


def similarity(a_hex, b_hex):
    if not a_hex or not b_hex:
        return 0.0
    maxb = len(hex_to_bits(a_hex))
    if maxb == 0:
        return 0.0
    d = hamming(a_hex, b_hex)
    return max(0.0, 1.0 - d / maxb)


def compute_hashes(img):
    return {
        "ahash": bits_to_hex(_bits_avg(img)),
        "dhash": bits_to_hex(_bits_dhash(img)),
        "phash": bits_to_hex(_bits_phash(img)),
    }


def label_for(score):
    if score >= 0.98:
        return "Exact / near-duplicate"
    if score >= 0.90:
        return "Very similar"
    if score >= 0.80:
        return "Similar"
    if score >= 0.65:
        return "Weak match"
    return "No match"


# --------------------------------------------------------------------------- #
# Deep local search: color histograms + ORB local features + score fusion
# All computed on-device — no external APIs involved.
# --------------------------------------------------------------------------- #

COLOR_BINS = 16          # 16x16 joint hue/saturation histogram = 256 bins
ORB_MAX_FEATURES = 800


def compute_color_hist(img, size=96):
    """Joint hue/saturation histogram (16x16), normalized to sum 1.

    Lighting-insensitive (value channel ignored) — robust to brightness
    edits while still capturing the image's palette.
    """
    small = img.convert("HSV").resize((size, size), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.uint16)
    hb = (arr[..., 0] >> 4) & 0x0F          # hue -> 16 bins (PIL hue is 0-255)
    sb = (arr[..., 1] >> 4) & 0x0F          # saturation -> 16 bins
    idx = (hb << 4) | sb                    # joint bin 0..255
    hist = np.bincount(idx.ravel(), minlength=256).astype(np.float32)
    total = float(hist.sum()) or 1.0
    return hist / total


def hist_intersection(a, b):
    """Histogram intersection similarity in [0, 1]."""
    return float(np.minimum(a, b).sum())


def _orb_detector():
    orb = getattr(_cv2_local, "orb", None)
    if orb is None:
        # Low edgeThreshold + fastThreshold keeps keypoints alive on small
        # or smooth images where the defaults would find almost nothing.
        orb = cv2.ORB_create(nfeatures=ORB_MAX_FEATURES, scaleFactor=1.2,
                             nlevels=10, edgeThreshold=15, fastThreshold=10)
        _cv2_local.orb = orb
    return orb


def _bf_matcher():
    m = getattr(_cv2_local, "bf", None)
    if m is None:
        m = cv2.BFMatcher(cv2.NORM_HAMMING)
        _cv2_local.bf = m
    return m


def compute_orb(img):
    """ORB keypoints + binary descriptors, or None if unavailable/too sparse."""
    if cv2 is None:
        return None
    work = img
    if max(img.size) > 1024:                # cap work resolution for speed
        work = img.copy()
        work.thumbnail((1024, 1024), Image.Resampling.BILINEAR)
    gray = np.asarray(work.convert("L"))
    try:
        kps, desc = _orb_detector().detectAndCompute(gray, None)
    except Exception:
        return None
    if desc is None or len(kps) < 8:
        return None
    pts = np.array([kp.pt for kp in kps], dtype=np.float32)
    return pts, desc


def extract_features(img):
    return {
        "hashes": compute_hashes(img),
        "color": compute_color_hist(img),
        "orb": compute_orb(img),
    }


def save_features(fid, feats):
    payload = {"color": feats["color"]}
    if feats.get("orb") is not None:
        pts, desc = feats["orb"]
        payload["pts"] = pts
        payload["desc"] = desc
    try:
        np.savez_compressed(os.path.join(FEATURES, fid + ".npz"), **payload)
    except Exception:
        pass                                    # never fail indexing on cache


def features_for(item):
    """Load cached features for an indexed item, rebuilding from the stored
    image if the cache is missing (pre-existing libraries)."""
    path = os.path.join(FEATURES, item["id"] + ".npz")
    if os.path.exists(path):
        try:
            with np.load(path) as z:
                pts = z["pts"] if "pts" in z.files else None
                desc = z["desc"] if "desc" in z.files else None
                return {"color": z["color"],
                        "orb": (pts, desc) if pts is not None else None}
        except Exception:
            pass
    try:
        with open(os.path.join(DB, item["path"]), "rb") as fh:
            img = Image.open(fh)
            img.load()
            img = img.convert("RGB")
    except Exception:
        return None
    feats = extract_features(img)
    save_features(item["id"], feats)
    return feats


def orb_similarity(q, t):
    """Match two ORB feature sets with ratio-test + RANSAC verification.

    Returns a score in [0, 1], or None when there is not enough local
    evidence to judge (featureless/small images) — callers then rely on
    the global signals instead.
    """
    if q is None or t is None or cv2 is None:
        return None
    pq, dq = q
    pt, dt = t
    if dq is None or dt is None or len(dq) < 8 or len(dt) < 8:
        return None
    try:
        knn = _bf_matcher().knnMatch(dq, dt, k=2)
    except Exception:
        return None
    good = [m for m, n in knn if m.distance < 0.75 * n.distance]
    # Sparse keypoints on both sides + almost no matches = ambiguous
    # (likely a low-texture image) — don't let it override global signals.
    if min(len(dq), len(dt)) < 40 and len(good) < 6:
        return None
    inliers = 0
    if len(good) >= 8:
        try:
            src = np.float32([pq[m.queryIdx] for m in good]).reshape(-1, 1, 2)
            dst = np.float32([pt[m.trainIdx] for m in good]).reshape(-1, 1, 2)
            try:
                cv2.setRNGSeed(12345)          # deterministic RANSAC
            except Exception:
                pass
            _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
            if mask is not None:
                inliers = int(mask.sum())
        except Exception:
            inliers = 0
    base = min(1.0, len(good) / 30.0)          # match abundance
    geo = min(1.0, inliers / 14.0)             # geometric consensus
    return 0.45 * base + 0.55 * geo


def fuse_scores(hash_sim, color_sim=None, orb_sim=None):
    """Fuse global (hash + color) and local (ORB) evidence into one score.

    The combined score is `max(global, global+ORB)`: ORB can boost a weak
    global match (crops, watermarks) but never punish a strong one when
    local evidence is thin (low-texture images).
    """
    wsum = 0.5
    acc = 0.5 * hash_sim
    if color_sim is not None:
        wsum += 0.3
        acc += 0.3 * color_sim
    g = acc / wsum
    if orb_sim is None:
        return g
    a = (acc + 0.5 * orb_sim) / (wsum + 0.5)
    return max(g, a)


def search_library(img, limit=60):
    """Deep-search the library against `img`.

    Returns (matches, library_size) where each match is a public item
    extended with `score` (0-100), `label` and a `scores` breakdown
    ({structure, color, local, ahash, dhash, phash}).
    """
    qf = extract_features(img)
    q_orb = qf["orb"]
    data = load_index()
    results = []
    for it in data["items"].values():
        hs = [similarity(qf["hashes"][k], it[k])
              for k in ("ahash", "dhash", "phash")]
        hsim = sum(hs) / len(hs)
        csim = osim = None
        feat = features_for(it)
        if feat is not None:
            csim = hist_intersection(qf["color"], feat["color"])
            osim = orb_similarity(q_orb, feat["orb"])
        score = fuse_scores(hsim, csim, osim)
        pub = public_item(it)
        pub["scores"] = {
            "structure": round(hsim * 100, 1),
            "color": round(csim * 100, 1) if csim is not None else None,
            "local": round(osim * 100, 1) if osim is not None else None,
            "ahash": round(hs[0] * 100, 1),
            "dhash": round(hs[1] * 100, 1),
            "phash": round(hs[2] * 100, 1),
        }
        pub["score"] = round(score * 100, 1)
        pub["label"] = label_for(score)
        results.append(pub)
    results.sort(key=lambda m: -m["score"])
    return results[:limit], len(data["items"])


# --------------------------------------------------------------------------- #
# EXIF extraction
# --------------------------------------------------------------------------- #
def _rat(v):
    try:
        return float(v)
    except Exception:
        try:
            return v[0] / v[1]
        except Exception:
            return None


def extract_exif(img):
    try:
        exif = img.getexif()
    except Exception:
        return {}
    if not exif:
        return {}
    out = {}
    tags = {
        271: "CameraMake", 272: "CameraModel", 305: "Software",
        306: "DateTime", 36867: "DateTimeOriginal",
        315: "Artist", 33432: "Copyright", 42036: "LensModel",
    }
    for tid, name in tags.items():
        try:
            val = exif.get(tid)
            if val:
                out[name] = str(val).strip()
        except Exception:
            pass
    try:
        gps = exif.get_ifd(0x8825)
        if gps:
            def to_deg(val):
                try:
                    return _rat(val[0]) + _rat(val[1]) / 60 + _rat(val[2]) / 3600
                except Exception:
                    return None
            lat = to_deg(gps.get(2))
            lon = to_deg(gps.get(4))
            if lat is not None and lon is not None:
                if gps.get(1) == "S":
                    lat = -lat
                if gps.get(3) == "W":
                    lon = -lon
                out["GPS"] = "%.5f, %.5f" % (lat, lon)
    except Exception:
        pass
    return out


# --------------------------------------------------------------------------- #
# Index persistence
# --------------------------------------------------------------------------- #
def load_index():
    if os.path.exists(INDEX):
        try:
            with open(INDEX) as f:
                return json.load(f)
        except Exception:
            pass
    return {"items": {}}


def save_index(data):
    tmp = INDEX + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, INDEX)


def add_image_to_db(stream, original_filename):
    img = Image.open(stream)
    img.load()
    exif = extract_exif(img)
    img = img.convert("RGB")
    file_id = hashlib.md5(
        (original_filename + str(time.time())).encode()
    ).hexdigest()[:12]
    ext = os.path.splitext(original_filename)[1].lower()
    if ext not in ALLOWED:
        ext = ".jpg"
    fname = file_id + ext
    img.save(os.path.join(DB, fname))

    thumb = img.copy()
    thumb.thumbnail((320, 320), Image.Resampling.LANCZOS)
    tname = file_id + "_thumb.jpg"
    thumb.save(os.path.join(THUMB, tname), "JPEG", quality=85)

    w, h = img.size
    feats = extract_features(img)
    hsh = feats["hashes"]
    save_features(file_id, feats)
    item = {
        "id": file_id,
        "filename": original_filename or fname,
        "path": fname,
        "thumb": tname,
        "ahash": hsh["ahash"],
        "dhash": hsh["dhash"],
        "phash": hsh["phash"],
        "width": w,
        "height": h,
        "size_bytes": os.path.getsize(os.path.join(DB, fname)),
        "exif": exif,
        "added": datetime.now(timezone.utc).isoformat(),
    }
    data = load_index()
    data["items"][file_id] = item
    save_index(data)
    return item


def index_folder(path, exts=ALLOWED):
    added = 0
    errors = 0
    for root, _, files in os.walk(path):
        for fn in files:
            if fn.lower().endswith(exts):
                fp = os.path.join(root, fn)
                try:
                    with open(fp, "rb") as f:
                        add_image_to_db(f, fn)
                    added += 1
                except Exception:
                    errors += 1
    return added, errors


# --------------------------------------------------------------------------- #
# Engine registry (for web "deep" search)
# --------------------------------------------------------------------------- #
ENGINES = [
    {"name": "Google Lens", "upload": "https://lens.google.com/",
     "search": "https://lens.google.com/uploadbyurl?url="},
    {"name": "Bing Visual Search", "upload": "https://www.bing.com/visualsearch",
     "search": "https://www.bing.com/images/search?q=imgurl:"},
    {"name": "TinEye", "upload": "https://tineye.com/",
     "search": "https://tineye.com/search?url="},
    {"name": "Yandex Images", "upload": "https://yandex.com/images/",
     "search": "https://yandex.com/images/search?rpt=imageview&url="},
    {"name": "Baidu Image", "upload": "https://image.baidu.com/",
     "search": ""},  # no reliable URL-search endpoint -> upload-page fallback
]


# --------------------------------------------------------------------------- #
# Duplicate clustering
# --------------------------------------------------------------------------- #
def find_duplicate_clusters(threshold=0.97):
    data = load_index()
    items = list(data["items"].values())
    parent = {it["id"]: it["id"] for it in items}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            best = max(
                similarity(a["ahash"], b["ahash"]),
                similarity(a["dhash"], b["dhash"]),
                similarity(a["phash"], b["phash"]),
            )
            if best >= threshold:
                union(a["id"], b["id"])

    clusters = {}
    for it in items:
        clusters.setdefault(find(it["id"]), []).append(it["id"])
    groups = [v for v in clusters.values() if len(v) > 1]
    groups.sort(key=len, reverse=True)
    return groups, len(items)


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/manifest.webmanifest")
def manifest():
    return send_from_directory(
        STATIC_DIR, "manifest.webmanifest", mimetype="application/manifest+json"
    )


@app.route("/sw.js")
def service_worker():
    resp = send_from_directory(
        STATIC_DIR, "sw.js", mimetype="application/javascript"
    )
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/api/engines")
def api_engines():
    return jsonify(ENGINES)


# --------------------------------------------------------------------------- #
# Server-side image fetch for "Search URL" (browser fetch is blocked by CORS)
# --------------------------------------------------------------------------- #
class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to public http(s) addresses (SSRF guard)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _assert_fetchable(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _assert_fetchable(url):
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only http:// or https:// URLs are supported")
    host = parts.hostname
    if not host:
        raise ValueError("URL has no host")
    try:
        infos = socket.getaddrinfo(
            host, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror:
        raise ValueError("Could not resolve host: %s" % host)
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            raise ValueError("Could not parse address for %s" % host)
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError("That address is not allowed from the server")


@app.route("/api/fetch-image")
def api_fetch_image():
    """Fetch a remote image server-side and return its bytes."""
    url = (request.args.get("url") or "").strip()
    if not url:
        return jsonify(error="Missing url parameter"), 400
    if len(url) > 2048:
        return jsonify(error="URL too long"), 400
    try:
        _assert_fetchable(url)
    except ValueError as e:
        return jsonify(error=str(e)), 400

    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Trace image fetcher)",
        "Accept": "image/*,*/*;q=0.8",
        "Accept-Encoding": "identity",
    })
    opener = urllib.request.build_opener(_SafeRedirect)
    try:
        with opener.open(req, timeout=15) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
            clen = resp.headers.get("Content-Length")
            if clen and clen.isdigit() and int(clen) > 32 * 1024 * 1024:
                return jsonify(error="Image too large (32 MB max)"), 400
            data = resp.read(32 * 1024 * 1024 + 1)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except Exception as e:
        return jsonify(error="Could not fetch that URL (%s)" % e), 400

    if len(data) > 32 * 1024 * 1024:
        return jsonify(error="Image too large (32 MB max)"), 400
    if not data:
        return jsonify(error="That URL returned nothing"), 400
    return send_file(io.BytesIO(data),
                     mimetype=ctype or "application/octet-stream")


@app.route("/api/index", methods=["POST"])
def api_index():
    if "image" not in request.files:
        return jsonify(error="No image provided"), 400
    f = request.files["image"]
    if not f.filename:
        return jsonify(error="Empty filename"), 400
    try:
        item = add_image_to_db(f.stream, f.filename)
    except Exception as e:
        return jsonify(error="Could not read image: %s" % e), 400
    return jsonify(item=public_item(item), library_size=len(load_index()["items"]))


@app.route("/api/index-folder", methods=["POST"])
def api_index_folder():
    payload = request.get_json(silent=True) or {}
    path = payload.get("path")
    if not path or not os.path.isdir(path):
        return jsonify(error="Invalid or missing folder path"), 400
    added, errors = index_folder(path)
    return jsonify(added=added, errors=errors,
                   library_size=len(load_index()["items"]))


def public_item(item):
    return {
        "id": item["id"],
        "filename": item["filename"],
        "ahash": item["ahash"],
        "dhash": item["dhash"],
        "phash": item["phash"],
        "width": item["width"],
        "height": item["height"],
        "size_bytes": item["size_bytes"],
        "exif": item.get("exif", {}),
        "added": item["added"],
        "thumb": "/api/thumb/" + item["id"],
        "file": "/api/file/" + item["id"],
    }


@app.route("/api/items")
def api_items():
    data = load_index()
    items = [public_item(it) for it in data["items"].values()]
    items.sort(key=lambda x: x["added"], reverse=True)
    return jsonify(items=items, library_size=len(items))


@app.route("/api/search", methods=["POST"])
def api_search():
    if "image" not in request.files:
        return jsonify(error="No image provided"), 400
    f = request.files["image"]
    if not f.filename:
        return jsonify(error="Empty filename"), 400
    try:
        img = Image.open(f.stream)
        img.load()
        img = img.convert("RGB")
    except Exception as e:
        return jsonify(error="Could not read image: %s" % e), 400

    qid = hashlib.md5(((f.filename or "q") + str(time.time())).encode()).hexdigest()[:12]
    qname = qid + ".jpg"
    img.save(os.path.join(UPLOAD, qname))

    matches, library_size = search_library(img, limit=60)
    strong = [m for m in matches if m["score"] >= 65]

    return jsonify(
        query="/api/query/" + qname,
        query_dims="%dx%d" % img.size,
        matches=matches,
        strong_count=len(strong),
        library_size=library_size,
    )


@app.route("/api/duplicates")
def api_duplicates():
    groups, total = find_duplicate_clusters()
    return jsonify(groups=groups, cluster_count=len(groups), total=total)


@app.route("/api/item/<item_id>", methods=["DELETE"])
def api_delete(item_id):
    data = load_index()
    it = data["items"].pop(item_id, None)
    if it:
        for p in (os.path.join(DB, it["path"]),
                  os.path.join(THUMB, it["thumb"]),
                  os.path.join(FEATURES, item_id + ".npz")):
            try:
                os.remove(p)
            except OSError:
                pass
        save_index(data)
        return jsonify(ok=True, library_size=len(data["items"]))
    return jsonify(ok=False), 404


@app.route("/api/clear", methods=["POST"])
def api_clear():
    data = load_index()
    for it in data["items"].values():
        for p in (os.path.join(DB, it["path"]),
                  os.path.join(THUMB, it["thumb"]),
                  os.path.join(FEATURES, it["id"] + ".npz")):
            try:
                os.remove(p)
            except OSError:
                pass
    save_index({"items": {}})
    return jsonify(ok=True, library_size=0)


@app.route("/api/query/<name>")
def api_query(name):
    return send_from_directory(UPLOAD, name)


@app.route("/api/file/<item_id>")
def api_file(item_id):
    data = load_index()
    it = data["items"].get(item_id)
    if not it:
        abort(404)
    return send_from_directory(DB, it["path"])


@app.route("/api/thumb/<item_id>")
def api_thumb(item_id):
    data = load_index()
    it = data["items"].get(item_id)
    if not it:
        abort(404)
    return send_from_directory(THUMB, it["thumb"])


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def cli_search(path):
    try:
        img = Image.open(path).convert("RGB")
    except Exception as e:
        print("Could not read image: %s" % e)
        sys.exit(1)
    matches, library_size = search_library(img, limit=20)
    if not library_size:
        print("Library is empty. Index images first (--index-folder).")
        sys.exit(0)
    print("Top matches for %s (library: %d images):" % (path, library_size))
    for m in matches:
        s = m["scores"]
        local = ("%3.0f" % s["local"]) if s.get("local") is not None else "  -"
        print("  %5.1f%%  %-28s  struct=%3.0f color=%3.0f local=%s  %dx%d" % (
            m["score"], m["filename"][:28], s["structure"], s["color"],
            local, m["width"], m["height"]))


def cli_duplicates():
    groups, total = find_duplicate_clusters()
    if not groups:
        print("No duplicates found (%d images)." % total)
        return
    print("%d duplicate cluster(s) among %d images:" % (len(groups), total))
    for i, grp in enumerate(groups, 1):
        print("  Cluster %d (%d images):" % (i, len(grp)))
        for gid in grp:
            print("    - %s" % gid)


def main():
    parser = argparse.ArgumentParser(description="Trace reverse image search")
    parser.add_argument("--serve", action="store_true",
                        help="run the web server (default)")
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("PORT", 5000)),
                        help="port to serve on (default: $PORT or 5000)")
    parser.add_argument("--index-folder", help="recursively index a folder of images")
    parser.add_argument("--search", help="search an image against the library")
    parser.add_argument("--duplicates", action="store_true",
                        help="list duplicate / near-duplicate clusters")
    args = parser.parse_args()

    if args.search:
        cli_search(args.search)
        return
    if args.duplicates:
        cli_duplicates()
        return
    if args.index_folder:
        added, errors = index_folder(args.index_folder)
        print("Indexed %d image(s), %d error(s). Library size: %d" %
              (added, errors, len(load_index()["items"])))
        return
    # default: serve
    app.run(host="0.0.0.0", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
