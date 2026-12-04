import io
import json
import os
import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

# Ensure project root is importable
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import app as trace_app


def make_gradient_image(size=(160, 120), flip=False) -> Image.Image:
    img = Image.new("RGB", size)
    draw = ImageDraw.Draw(img)
    w, h = size
    for x in range(w):
        t = x / max(1, w - 1)
        if flip:
            t = 1.0 - t
        r = int(240 * t + 20 * (1 - t))
        g = int(120 * (1 - abs(t - 0.5) * 2))
        b = int(40 * t + 220 * (1 - t))
        draw.line([(x, 0), (x, h)], fill=(r, g, b))
    draw.ellipse([w * 0.25, h * 0.2, w * 0.65, h * 0.75], fill=(255, 220, 120))
    return img


def make_checker_image(size=(160, 120), cell=20) -> Image.Image:
    img = Image.new("RGB", size, (25, 30, 45))
    draw = ImageDraw.Draw(img)
    w, h = size
    for y in range(0, h, cell):
        for x in range(0, w, cell):
            if ((x // cell) + (y // cell)) % 2 == 0:
                draw.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(235, 240, 250))
    return img


def make_textured_image(size=(320, 240), seed=7) -> Image.Image:
    """Deterministic high-texture image (plenty of ORB keypoints)."""
    import random
    rng = random.Random(seed)
    base = (rng.randrange(40, 200), rng.randrange(40, 200), rng.randrange(40, 200))
    img = Image.new("RGB", size, base)
    draw = ImageDraw.Draw(img)
    w, h = size
    for _ in range(45):
        x0 = rng.randrange(0, w - 30)
        y0 = rng.randrange(0, h - 30)
        x1 = x0 + rng.randrange(15, 80)
        y1 = y0 + rng.randrange(15, 80)
        col = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        if rng.random() < 0.5:
            draw.rectangle([x0, y0, x1, y1], fill=col,
                           outline=(255, 255, 255), width=2)
        else:
            draw.ellipse([x0, y0, x1, y1], fill=col,
                         outline=(0, 0, 0), width=2)
    for _ in range(20):
        draw.line([(rng.randrange(w), rng.randrange(h)),
                   (rng.randrange(w), rng.randrange(h))],
                  fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)),
                  width=3)
    return img


def img_bytes(img: Image.Image, fmt="JPEG", **save_kw) -> io.BytesIO:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **save_kw)
    buf.seek(0)
    return buf


@pytest.fixture()
def client(tmp_path):
    trace_app.set_data_dir(str(tmp_path / "data"))
    trace_app.app.config["TESTING"] = True
    with trace_app.app.test_client() as c:
        yield c
    # Restore default data path after test
    trace_app.set_data_dir(os.path.join(trace_app.BASE, "data"))


# --------------------------------------------------------------------------- #
# Perceptual hashing unit tests
# --------------------------------------------------------------------------- #
def test_identical_images_score_100():
    img = make_gradient_image()
    h1 = trace_app.compute_hashes(img)
    h2 = trace_app.compute_hashes(img.copy())
    for k in ("ahash", "dhash", "phash"):
        assert h1[k] == h2[k]
        assert trace_app.similarity(h1[k], h2[k]) == 1.0
    assert trace_app.label_for(1.0) == "Exact / near-duplicate"


def test_resized_recompressed_copy_remains_near_duplicate():
    orig = make_gradient_image((240, 180))
    buf = img_bytes(orig.resize((120, 90)), fmt="JPEG", quality=70)
    degraded = Image.open(buf).convert("RGB")

    h_orig = trace_app.compute_hashes(orig)
    h_deg = trace_app.compute_hashes(degraded)
    best = max(trace_app.similarity(h_orig[k], h_deg[k]) for k in ("ahash", "dhash", "phash"))
    assert best >= 0.95


def test_unrelated_images_have_low_similarity():
    a = make_gradient_image()
    b = make_checker_image()
    ha = trace_app.compute_hashes(a)
    hb = trace_app.compute_hashes(b)
    best = max(trace_app.similarity(ha[k], hb[k]) for k in ("ahash", "dhash", "phash"))
    assert best < 0.80


def test_label_thresholds():
    assert trace_app.label_for(0.99) == "Exact / near-duplicate"
    assert trace_app.label_for(0.92) == "Very similar"
    assert trace_app.label_for(0.83) == "Similar"
    assert trace_app.label_for(0.70) == "Weak match"
    assert trace_app.label_for(0.40) == "No match"


# --------------------------------------------------------------------------- #
# EXIF extraction tests
# --------------------------------------------------------------------------- #
def test_exif_and_gps_extraction():
    from fractions import Fraction

    img = make_gradient_image((80, 60))
    exif = img.getexif()
    exif[271] = "Canon"
    exif[272] = "EOS R5"
    exif[36867] = "2026:07:04 14:22:09"
    # GPS IFD: 37 deg 46 min 29.75 sec N, 122 deg 25 min 9.80 sec W
    exif[0x8825] = {
        1: "N",
        2: (Fraction(37, 1), Fraction(46, 1), Fraction(2975, 100)),
        3: "W",
        4: (Fraction(122, 1), Fraction(25, 1), Fraction(980, 100)),
    }
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    buf.seek(0)
    reloaded = Image.open(buf)

    meta = trace_app.extract_exif(reloaded)
    assert meta["CameraMake"] == "Canon"
    assert meta["CameraModel"] == "EOS R5"
    assert meta["DateTimeOriginal"] == "2026:07:04 14:22:09"
    assert "GPS" in meta
    lat_s, lon_s = [float(x) for x in meta["GPS"].split(",")]
    assert abs(lat_s - 37.77493) < 0.001
    assert abs(lon_s - (-122.41939)) < 0.001


# --------------------------------------------------------------------------- #
# Web UI & PWA tests
# --------------------------------------------------------------------------- #
def test_home_page_and_pwa_assets(client):
    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "Trace — Reverse Image Search" in html
    assert 'id="brandHome"' in html
    assert 'rel="manifest" href="/manifest.webmanifest"' in html
    assert 'name="theme-color"' in html

    m_res = client.get("/manifest.webmanifest")
    assert m_res.status_code == 200
    assert "manifest+json" in m_res.content_type
    manifest = json.loads(m_res.get_data(as_text=True))
    assert manifest["short_name"] == "Trace"
    assert manifest["display"] == "standalone"
    sizes = {ic["sizes"] for ic in manifest["icons"]}
    assert {"192x192", "512x512"}.issubset(sizes)
    for ic in manifest["icons"]:
        ic_res = client.get(ic["src"])
        assert ic_res.status_code == 200

    sw_res = client.get("/sw.js")
    assert sw_res.status_code == 200
    assert sw_res.headers.get("Service-Worker-Allowed") == "/"


def test_engines_endpoint_has_five_engines_no_emojis(client):
    res = client.get("/api/engines")
    assert res.status_code == 200
    engines = res.get_json()
    assert len(engines) == 5
    names = {e["name"] for e in engines}
    assert "Google Lens" in names
    assert "TinEye" in names
    for e in engines:
        assert "emoji" not in e


def test_fetch_image_endpoint_validates_urls(client):
    # Missing url
    assert client.get("/api/fetch-image").status_code == 400
    # Non-http scheme
    r = client.get("/api/fetch-image?url=ftp://example.com/x.jpg")
    assert r.status_code == 400
    assert "http" in r.get_json()["error"]
    # Private / loopback addresses are blocked (SSRF guard)
    for bad in ("http://127.0.0.1/x.jpg", "http://192.168.1.10/x.jpg",
                "http://169.254.169.254/latest/meta-data/"):
        r = client.get("/api/fetch-image?url=" + bad)
        assert r.status_code == 400


# --------------------------------------------------------------------------- #
# Indexing, Search, Duplicates & Deletion API tests
# --------------------------------------------------------------------------- #
def test_index_search_duplicates_and_clear_flow(client, tmp_path):
    orig = make_gradient_image((200, 150))
    near_dup = orig.resize((100, 75))
    other = make_checker_image((200, 150))

    # Index original + near duplicate + unrelated
    r1 = client.post("/api/index", data={"image": (img_bytes(orig, "PNG"), "sunset.png")})
    assert r1.status_code == 200
    id1 = r1.get_json()["item"]["id"]

    r2 = client.post(
        "/api/index",
        data={"image": (img_bytes(near_dup, "JPEG", quality=80), "sunset_small.jpg")},
    )
    assert r2.status_code == 200
    id2 = r2.get_json()["item"]["id"]

    r3 = client.post("/api/index", data={"image": (img_bytes(other, "PNG"), "checker.png")})
    assert r3.status_code == 200
    assert r3.get_json()["library_size"] == 3

    # Thumbnail & original file routes work
    assert client.get(f"/api/thumb/{id1}").status_code == 200
    assert client.get(f"/api/file/{id1}").status_code == 200
    assert client.get("/api/file/doesnotexist").status_code == 404

    # Search with modified sunset -> sunset & sunset_small rank ahead of checker
    s_res = client.post(
        "/api/search",
        data={"image": (img_bytes(near_dup, "JPEG", quality=65), "query.jpg")},
    )
    assert s_res.status_code == 200
    s_json = s_res.get_json()
    assert s_json["library_size"] == 3
    assert s_json["strong_count"] >= 2
    top_ids = [m["id"] for m in s_json["matches"][:2]]
    assert set(top_ids) == {id1, id2}
    assert s_json["matches"][0]["score"] >= 95.0
    assert client.get(s_json["query"]).status_code == 200

    # Duplicate clustering groups sunset + sunset_small, excludes checker
    d_res = client.get("/api/duplicates")
    assert d_res.status_code == 200
    d_json = d_res.get_json()
    assert d_json["cluster_count"] == 1
    assert set(d_json["groups"][0]) == {id1, id2}

    # Delete one item, then clear all
    del_res = client.delete(f"/api/item/{id2}")
    assert del_res.status_code == 200
    assert del_res.get_json()["library_size"] == 2

    clr_res = client.post("/api/clear")
    assert clr_res.status_code == 200
    assert clr_res.get_json()["library_size"] == 0


def test_folder_bulk_indexing_and_validation(client, tmp_path):
    bad = client.post("/api/index-folder", json={"path": str(tmp_path / "missing")})
    assert bad.status_code == 400

    photos = tmp_path / "photos"
    sub = photos / "nested"
    sub.mkdir(parents=True)
    make_gradient_image().save(photos / "a.jpg")
    make_checker_image().save(sub / "b.png")

    ok = client.post("/api/index-folder", json={"path": str(photos)})
    assert ok.status_code == 200
    body = ok.get_json()
    assert body["added"] == 2
    assert body["errors"] == 0
    assert body["library_size"] == 2


# --------------------------------------------------------------------------- #
# CLI integration test
# --------------------------------------------------------------------------- #
def test_cli_index_search_and_duplicates(tmp_path):
    env = os.environ.copy()
    env["TRACE_DATA_DIR"] = str(tmp_path / "cli_data")

    folder = tmp_path / "batch"
    folder.mkdir()
    img = make_gradient_image((160, 120))
    img.save(folder / "one.png")
    img.resize((80, 60)).save(folder / "one_small.jpg", quality=85)

    idx = subprocess.run(
        [sys.executable, "app.py", "--index-folder", str(folder)],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    )
    assert "Indexed 2 image(s)" in idx.stdout

    srch = subprocess.run(
        [sys.executable, "app.py", "--search", str(folder / "one.png")],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    )
    assert "100.0%" in srch.stdout

    dups = subprocess.run(
        [sys.executable, "app.py", "--duplicates"],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    )
    assert "1 duplicate cluster(s)" in dups.stdout


# --------------------------------------------------------------------------- #
# Deep local search: color histogram, ORB, fusion, crop matching
# --------------------------------------------------------------------------- #
def test_color_histogram_similarity():
    a = trace_app.compute_color_hist(make_gradient_image())
    b = trace_app.compute_color_hist(make_gradient_image())
    c = trace_app.compute_color_hist(make_checker_image())
    assert trace_app.hist_intersection(a, b) > 0.97
    assert trace_app.hist_intersection(a, c) < 0.6
    # Histograms are normalized
    assert abs(float(a.sum()) - 1.0) < 1e-5


def test_fusion_scores_never_punish_strong_global_match():
    f = trace_app.fuse_scores
    assert f(1.0, 1.0, 1.0) == pytest.approx(1.0)
    assert f(1.0, 1.0, None) == pytest.approx(1.0)
    assert f(0.0, 0.0, None) == 0.0
    # ORB boosts a weak global match (crop scenario)...
    assert f(0.55, 0.7, 0.9) > f(0.55, 0.7, None)
    # ...but never drags down a strong one when local evidence is thin
    assert f(0.98, 0.99, 0.3) >= f(0.98, 0.99, None) - 1e-9
    # Color-less fallback still works
    assert f(0.9, None, None) == pytest.approx(0.9)


def test_search_returns_deep_score_breakdown(client):
    img = make_gradient_image()
    client.post("/api/index", data={
        "image": (img_bytes(img, "PNG"), "a.png")}, content_type="multipart/form-data")
    r = client.post("/api/search", data={
        "image": (img_bytes(img, "JPEG", quality=90), "q.jpg")}, content_type="multipart/form-data")
    assert r.status_code == 200
    m = r.get_json()["matches"][0]
    for key in ("structure", "color", "local", "ahash", "dhash", "phash"):
        assert key in m["scores"]
    assert 0 <= m["score"] <= 100
    assert m["scores"]["structure"] >= 90


@pytest.mark.skipif(trace_app.cv2 is None, reason="OpenCV not available")
def test_deep_search_matches_heavily_cropped_image(client):
    """The headline capability: find the source image from a 25% crop,
    where whole-image hashes alone would fail."""
    src = make_textured_image(seed=11)
    other = make_textured_image(seed=99)
    r1 = client.post("/api/index", data={
        "image": (img_bytes(src, "PNG"), "src.png")}, content_type="multipart/form-data")
    id1 = r1.get_json()["item"]["id"]
    r2 = client.post("/api/index", data={
        "image": (img_bytes(other, "PNG"), "other.png")}, content_type="multipart/form-data")
    id2 = r2.get_json()["item"]["id"]

    crop = src.crop((60, 45, 220, 165))          # 160x120 = 25% of the source
    r = client.post("/api/search", data={
        "image": (img_bytes(crop, "PNG"), "crop.png")}, content_type="multipart/form-data")
    matches = r.get_json()["matches"]
    assert matches[0]["id"] == id1, "crop must rank its source first"
    assert matches[0]["scores"]["local"] is not None
    assert matches[0]["scores"]["local"] >= 40
    assert matches[1]["id"] == id2
    assert matches[0]["score"] - matches[1]["score"] >= 5
