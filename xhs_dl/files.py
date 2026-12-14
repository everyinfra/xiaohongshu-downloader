"""Saving media, JSON and CSV. Every file is written to a temporary name first, so a finished name means a finished file."""
from __future__ import annotations

import csv
import hashlib
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"
EXT = {"image/heif": "heif", "image/heic": "heif", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
       "image/avif": "avif", "video/mp4": "mp4"}
GENERIC = {"application/octet-stream", "binary/octet-stream"}
CHUNK = 1 << 18


def sniff(path: Path) -> str | None:
    """Extension from the first bytes, for hosts that answer with a generic content type."""
    with open(path, "rb") as fh:
        head = fh.read(16)
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        return "avif" if brand == b"avif" else "heif" if brand in (b"heic", b"heix", b"mif1", b"msf1", b"hevc") else "mp4"
    return None


class DownloadError(Exception):
    pass


def fetch(url: str, stem: Path, retries: int = 4, sleep=time.sleep) -> Path:
    """Download url to stem.<ext>, the extension taken from the response. An interrupted transfer continues where it stopped."""
    # The link's path names the exact file; its signature changes every time. A partial file is only continued from the same path,
    # so two versions of one video never end up in a single file.
    tag = hashlib.sha256(urllib.parse.urlsplit(url).path.encode()).hexdigest()[:8]
    part = stem.with_name(f"{stem.name}.{tag}.part")
    last = "no attempt made"
    for attempt in range(retries + 1):
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": UA, **({"Range": f"bytes={have}-"} if have else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as resp:
                kind = resp.headers.get_content_type()
                if kind not in EXT and kind not in GENERIC:
                    raise DownloadError(f"unexpected content type {kind}")
                resumed = resp.status == 206
                total = _total(resp, have if resumed else 0)
                with open(part, "ab" if resumed else "wb") as out:
                    while chunk := resp.read(CHUNK):
                        out.write(chunk)
            size = part.stat().st_size
            if size and (total is None or size == total):
                ext = EXT.get(kind) or sniff(part)
                if not ext:
                    part.unlink()
                    raise DownloadError("the file is not an image or a video")
                final = stem.with_name(f"{stem.name}.{ext}")
                os.replace(part, final)
                for old in stem.parent.glob(stem.name + ".*.part"):
                    old.unlink(missing_ok=True)
                return final
            last = f"got {size} of {total} bytes"
            if total is not None and size > total:
                part.unlink()
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code == 416:  # the partial file does not match the remote one: start again
                part.unlink(missing_ok=True)
            elif exc.code not in (408, 429) and exc.code < 500:
                break
        except (OSError, http.client.HTTPException) as exc:
            last = str(exc) or type(exc).__name__
        if attempt < retries:
            sleep(min(2 ** attempt, 15))
    raise DownloadError(last)


def _total(resp, offset: int) -> int | None:
    length = resp.headers.get("Content-Length")
    return offset + int(length) if length and length.isdigit() else None


def to_jpg(src: Path) -> Path:
    """Save a JPG copy next to src and return it."""
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()
    dst = src.with_suffix(".jpg")
    tmp = src.with_suffix(".jpg.part")
    with Image.open(src) as im:
        im.convert("RGB").save(tmp, "JPEG", quality=95)
    os.replace(tmp, dst)
    return dst


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _cell(value):
    if isinstance(value, list) and not any(isinstance(v, (dict, list)) for v in value):
        value = ";".join(map(str, value))
    elif isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    # Text comes from strangers: keep spreadsheet apps from running a cell that starts like a formula.
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def write_csv(path: Path, rows: list[dict], first: list[str]) -> None:
    """UTF-8 with BOM so Excel opens Chinese text correctly. Columns in `first` lead, the rest follow in API order."""
    seen = {k: None for row in rows for k in row}
    cols = [c for c in first if c in seen] + [c for c in seen if c not in first and c != "next_page_token"]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols or first, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: _cell(v) for k, v in row.items()} for row in rows)
    os.replace(tmp, path)
