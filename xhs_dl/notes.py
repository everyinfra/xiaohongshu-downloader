"""Download whole notes: text, counts, original images or video."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import files
from .api import ApiError, Client, rows_of

NOTE_ID = re.compile(r"(?:/(?:explore|discovery/item|item)/|/user/profile/[0-9a-f]{24}/|^)([0-9a-f]{24})(?![0-9a-f])")
IMAGE_WORKERS = 4


class NoteError(Exception):
    pass


def note_id(target: str) -> str | None:
    """The 24-character note ID in a link, or None for a share short link (the API resolves those)."""
    m = NOTE_ID.search(target.strip())
    return m.group(1) if m else None


def read_targets(args: list[str], input_file: str | None) -> list[str]:
    """Links from the command line and from a file: one per line, text after a tab and lines starting with # are ignored."""
    lines = list(args)
    if input_file:
        lines += Path(input_file).read_text(encoding="utf-8-sig").splitlines()
    out, seen = [], set()
    for line in lines:
        target = line.split("\t")[0].strip()
        key = note_id(target) or target
        if target and not target.startswith("#") and key not in seen:
            seen.add(key)
            out.append(target)
    return out


def is_complete(folder: Path) -> bool:
    """note.json is written last and lists every file, so a listed and present set means nothing is left to do."""
    try:
        names = json.loads((folder / "note.json").read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return bool(names) and all((folder / n).is_file() for n in names)


def add_jpgs(folder: Path) -> None:
    for src in sorted(folder.iterdir()):
        if src.suffix in (".heif", ".webp") and not src.with_suffix(".jpg").exists():
            files.to_jpg(src)


def download(client: Client, target: str, out: Path, jpg: bool = False, video_url: str | None = None) -> tuple[str, Path, dict]:
    """Return (status, folder, note); status is "skipped" when an earlier run already finished this note."""
    known = note_id(target)
    if known and is_complete(out / known):
        if jpg:
            add_jpgs(out / known)
        return "skipped", out / known, {}
    data = client.call("note", {"url": target})
    rows = rows_of(data)
    if not rows:
        raise NoteError(f"no note returned ({data.get('empty_reason') or 'empty result'})")
    note = rows[0]
    nid = str(note.get("id") or known or "")
    if not re.fullmatch(r"[0-9a-f]{24}", nid):
        raise NoteError("the response has no valid note ID")
    folder = out / nid
    folder.mkdir(parents=True, exist_ok=True)
    saved = [_video(client, note, target, folder, video_url)] if note.get("is_video") else _images(note, folder)
    files.write_json(folder / "note.json", {**note, "files": [p.name for p in saved]})
    if jpg:
        add_jpgs(folder)
    return "saved", folder, note


def _images(note: dict, folder: Path) -> list[Path]:
    urls = [u for u in note.get("images") or [] if u]
    if not urls:
        raise NoteError("the note has no image links")
    width = max(2, len(str(len(urls))))

    def one(item):
        stem = folder / f"{item[0]:0{width}d}"
        done = [p for p in folder.glob(stem.name + ".*") if p.suffix != ".part"]
        original = [p for p in done if p.suffix != ".jpg"]  # a JPG next to another format is the --jpg copy
        return (original or done)[0] if done else files.fetch(item[1], stem)

    with ThreadPoolExecutor(IMAGE_WORKERS) as pool:
        return list(pool.map(one, enumerate(urls, 1)))


def _video(client: Client, note: dict, target: str, folder: Path, url: str | None) -> Path:
    done = folder / "video.mp4"
    if done.is_file():
        return done
    if url:  # search and user results already carry the video link: use it and save a call
        try:
            return files.fetch(url, folder / "video")
        except files.DownloadError:
            pass
    rows = rows_of(client.call("video", {"url": target}))
    url = rows[0].get("video_url") if rows else None
    if not url:
        raise NoteError("no video link returned")
    return files.fetch(url, folder / "video")


def download_many(client: Client, targets: list[str], out: Path, workers: int, jpg: bool, log, hints: dict | None = None) -> list[tuple[str, str]]:
    """Download every target and return the failures as (target, reason). A key or balance problem stops the remaining ones."""
    failed, stop = [], []

    def one(target):
        if stop:
            return target, None, stop[0]
        try:
            return target, download(client, target, out, jpg, (hints or {}).get(note_id(target))), None
        except ApiError as exc:
            if exc.fatal:
                stop.append(str(exc))
            return target, None, str(exc)
        except (NoteError, files.DownloadError, OSError) as exc:
            return target, None, str(exc)

    with ThreadPoolExecutor(max(1, workers)) as pool:
        for i, (target, done, why) in enumerate(pool.map(one, targets), 1):
            head = f"[{i}/{len(targets)}]"
            if done is None:
                failed.append((target, why))
                log(f"{head} FAILED {target}: {why}")
                continue
            status, folder, note = done
            count = len(json.loads((folder / "note.json").read_text(encoding="utf-8"))["files"])
            log(f"{head} {status} {folder}/ ({count} file{'s' * (count != 1)}) {(note.get('title') or '')[:40]}".rstrip())
    return failed
