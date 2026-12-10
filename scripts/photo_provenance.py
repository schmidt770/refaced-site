#!/usr/bin/env python3
"""Реестр происхождения фото каталога: scripts/photo_sources.json.

Фото оправы показывается на сайте ТОЛЬКО если для её sku есть запись со статусом
"verified" и MD5 файла assets/img/frames/<sku>.jpg совпадает с MD5 в записи.
Запись доказывает бренд + модель + код цвета: страница товара (page), исходная
картинка (image) и текст со страницы (proof), по которому сверены модель и цвет.

Статусы:
  verified — фото сверено глазами со страницей (модель + цвет), можно показывать;
  pending  — найдено fetch_photos.py автоматически, ждёт ручной проверки;
  rejected — фото снято после проверки (reason); fetch_photos.py эту позицию не ищет,
             пока запись не удалена вручную.

Команды:
  python3 scripts/photo_provenance.py check              — сверка файлов и реестра
  python3 scripts/photo_provenance.py prune              — удалить файлы без записи / с чужим MD5
  python3 scripts/photo_provenance.py approve SKU [SKU…] — перевести pending в verified после проверки
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
FRAMES_DIR = BASE_DIR / "assets" / "img" / "frames"
SOURCES_JSON = BASE_DIR / "scripts" / "photo_sources.json"

STATUS_VERIFIED = "verified"
STATUS_PENDING = "pending"
STATUS_REJECTED = "rejected"


def load_sources() -> Dict[str, Dict[str, Any]]:
    if not SOURCES_JSON.is_file():
        return {}
    data = json.loads(SOURCES_JSON.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def save_sources(sources: Dict[str, Dict[str, Any]]) -> None:
    ordered = {k: sources[k] for k in sorted(sources)}
    SOURCES_JSON.write_text(json.dumps(ordered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def frame_path(sku: str) -> Path:
    return FRAMES_DIR / f"{sku}.jpg"


def verified_photo(sku: str, sources: Dict[str, Dict[str, Any]]) -> str:
    """Относительный путь к фото, если оно подтверждено записью реестра, иначе ""."""
    entry = sources.get(sku)
    if not entry or entry.get("status") != STATUS_VERIFIED:
        return ""
    path = frame_path(sku)
    if not path.is_file() or file_md5(path) != entry.get("md5"):
        return ""
    return f"assets/img/frames/{sku}.jpg"


def unverified_frames(sources: Dict[str, Dict[str, Any]]) -> List[Path]:
    """Файлы фото без записи в реестре или с MD5, не совпадающим с записью."""
    bad: List[Path] = []
    for path in sorted(FRAMES_DIR.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        entry = sources.get(path.stem)
        if path.suffix.lower() != ".jpg" or not entry or file_md5(path) != entry.get("md5"):
            bad.append(path)
    return bad


def prune_unverified_frames(sources: Dict[str, Dict[str, Any]]) -> List[str]:
    removed: List[str] = []
    for path in unverified_frames(sources):
        path.unlink()
        removed.append(path.name)
    return removed


def add_pending(
    sources: Dict[str, Dict[str, Any]],
    sku: str,
    *,
    page: str,
    image: str,
    proof: str,
    method: str,
    md5: str,
) -> None:
    sources[sku] = {
        "status": STATUS_PENDING,
        "page": page,
        "image": image,
        "proof": proof,
        "method": method,
        "md5": md5,
        "found_at": _dt.date.today().isoformat(),
    }


def approve(sources: Dict[str, Dict[str, Any]], skus: List[str]) -> List[str]:
    done: List[str] = []
    today = _dt.date.today().isoformat()
    for sku in skus:
        entry = sources.get(sku)
        if not entry:
            print(f"  {sku}: нет записи в реестре")
            continue
        path = frame_path(sku)
        if not path.is_file() or file_md5(path) != entry.get("md5"):
            print(f"  {sku}: файл отсутствует или MD5 не совпадает — не подтверждено")
            continue
        entry["status"] = STATUS_VERIFIED
        entry["verified_at"] = today
        done.append(sku)
    return done


def _check(sources: Dict[str, Dict[str, Any]]) -> int:
    verified = [s for s, e in sources.items() if e.get("status") == STATUS_VERIFIED]
    pending = [s for s, e in sources.items() if e.get("status") == STATUS_PENDING]
    rejected = [s for s, e in sources.items() if e.get("status") == STATUS_REJECTED]
    broken = [s for s in verified if not verified_photo(s, sources)]
    stray = unverified_frames(sources)
    print(
        f"Записей: {len(sources)} (verified {len(verified)}, pending {len(pending)}, rejected {len(rejected)})"
    )
    for s in broken:
        print(f"  verified без файла или с другим MD5: {s}")
    for p in stray:
        print(f"  файл без подтверждённой записи: {p.name}")
    for s in pending:
        print(f"  ждёт проверки: {s} — {sources[s].get('page', '')}")
    return 1 if broken or stray else 0


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "check"
    sources = load_sources()
    if cmd == "check":
        return _check(sources)
    if cmd == "prune":
        removed = prune_unverified_frames(sources)
        print(f"Удалено файлов: {len(removed)}")
        for name in removed:
            print(f"  {name}")
        return 0
    if cmd == "approve" and len(args) > 1:
        done = approve(sources, args[1:])
        save_sources(sources)
        print(f"Подтверждено: {len(done)}")
        return 0 if len(done) == len(args) - 1 else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
