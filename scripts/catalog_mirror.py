#!/usr/bin/env python3
"""Mirror only the public catalog and new, already published product JPEGs.
No ERP login, private registry, customer or deployment access. No remote writes.
"""
import datetime
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

ORIGIN = "https://refaced.ru/"
CATALOG = "assets/data/catalog.json"
REGISTRY = "scripts/photo_sources.json"
TEXT = set("sku brand model modelRaw title type photo audience material color lens rim size note".split())
KEYS = TEXT | {"price", "stock", "boutiques", "shapes"}
STORES = ("moyka", "petrovsky")
MSK = datetime.timezone(datetime.timedelta(hours=3))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Unexpected redirect from production")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def fetch(path, limit, content_type):
    req = Request(ORIGIN + path, headers={"Cache-Control": "no-cache", "User-Agent": "REFACED-Catalog-Mirror/1"})
    with build_opener(NoRedirect()).open(req, timeout=30) as resp:
        check(resp.status == 200 and resp.headers.get_content_type() == content_type, "Invalid response")
        raw = resp.read(limit + 1)
    check(0 < len(raw) <= limit, "Response size outside limits")
    return raw


def clean(value):
    return (isinstance(value, str) and len(value) <= 300 and
            not re.search(r'[\x00-\x1f<>@]|://', value))


def validate(data, old, day):
    check(set(data) == set(old) and data["source"] == "itigris-optima", "Unknown feed")
    check(data["updatedAt"] == day and data["boutiques"] == old["boutiques"], "Stale or unknown source")
    items = data["products"]
    check(isinstance(items, list) and len(items) == data["totalProducts"] and
          old["totalProducts"] * .70 <= len(items) <= old["totalProducts"] * 2, "Unexpected catalog size")
    check(sum(bool(p["photo"]) for p in items) == data["withPhotoCount"], "Photo count mismatch")
    seen = set()
    for p in items:
        check(set(p) in (KEYS, KEYS | {"pricesByBoutique"}), "Unexpected product fields")
        check(all(clean(p[x]) for x in TEXT) and isinstance(p["shapes"], list) and
              len(p["shapes"]) <= 50 and all(clean(v) for v in p["shapes"]), "Unexpected product values")
        k = p["sku"]
        check(re.fullmatch(r'[\w-]+', k) and len(k.encode()) <= 210 and k.casefold() not in seen,
              "Invalid or duplicate SKU")
        seen.add(k.casefold())
        check(not p["photo"] or p["photo"] == f"assets/img/frames/{k}.jpg", "Unexpected photo path")
        check(p["type"] in ("Оправы", "Солнцезащитные очки") and p["brand"], "Invalid category")
        stock = p["stock"]
        check(set(stock) == {*STORES, "total"} and all(type(n) is int and n >= 0 for n in stock.values()),
              "Unexpected stock fields")
        check(sum(stock[b] for b in STORES) == stock["total"] > 0 and
              p["boutiques"] == [b for b in STORES if stock[b]], "Stock mismatch")
        check(type(p["price"]) is int and 0 < p["price"] < 100000000, "Invalid price")
        if "pricesByBoutique" in p:
            groups = p["pricesByBoutique"]
            check(set(groups) == set(p["boutiques"]) and
                  all(isinstance(v, list) and 0 < len(v) <= stock[b] for b, v in groups.items()) and
                  all(type(n) is int and 0 < n <= p["price"] for v in groups.values() for n in v) and
                  max(n for v in groups.values() for n in v) == p["price"], "Invalid store prices")


def sync(root, raw, day, download=fetch):
    root = root.resolve()
    path = root / CATALOG
    reg_path = root / REGISTRY
    photos = root / "assets/img/frames"
    for file in (path, reg_path, photos):
        check(file.resolve() == file.absolute(), "Unexpected symlink")
    old, data = json.loads(path.read_bytes()), json.loads(raw)
    validate(data, old, day)
    registry = json.loads(reg_path.read_bytes())
    pending = {}
    for p in data["products"]:
        if not p["photo"]:
            continue
        target = root / p["photo"]
        k = p["sku"]
        check(not target.is_symlink() and target.parent == photos, "Unsafe target")
        if target.is_file():
            entry = registry.get(k, {})
            check(entry.get("status") == "verified" and
                  entry.get("md5") == hashlib.md5(target.read_bytes()).hexdigest(), "Existing photo conflict")
            continue
        check(k not in registry, "Existing registry conflict")
        url = quote(p["photo"])
        img = download(url, 1000000, "image/jpeg")
        check(img.startswith(b"\xff\xd8\xff") and img.endswith(b"\xff\xd9"), "Invalid JPEG")
        digest = hashlib.md5(img).hexdigest()
        check(not any(digest == e.get("md5") for e in registry.values()), "Duplicate image")
        # This is a mirror receipt. Original manufacturer evidence stays on the server.
        registry[k] = dict(status="verified", source="refaced-production", page=ORIGIN+"#collection",
                           image=ORIGIN+url, proof="Published photo for "+k+" on refaced.ru",
                           md5=digest, sha256=hashlib.sha256(img).hexdigest(), method="public-catalog-mirror",
                           mirrored_at=day, rights="not_documented")
        pending[target] = img
    for target, img in pending.items():
        with target.open("xb") as file:
            file.write(img)
    if pending:
        reg_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    if old != data:
        path.write_bytes(raw)
    print(f"Checked {len(data['products'])} products; new photos: {len(pending)}; changed: {old != data}")


def main():
    root = Path(__file__).resolve().parents[1]
    day = datetime.datetime.now(MSK).strftime("%d.%m.%Y")
    for attempt in range(8):
        status = json.loads(fetch("api/catalog.php", 8192, "application/json"))
        if status["updatedAt"] == day and status["photoCheck"] == day:
            break
        if attempt < 7:
            time.sleep(30)
    else:
        raise RuntimeError("The daily production refresh has not finished")
    version = status["version"]
    check(re.fullmatch(r"\d+-\d+", version), "Invalid version")
    raw = fetch(CATALOG+"?v="+version, 8_000_000, "application/json")
    sync(root, raw, day)


if __name__ == "__main__":
    main()
