"""Command line: download, search, comments, user."""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from . import __version__, files, notes
from .api import ApiError, Client, rows_of

NOTE_COLS = ["id", "url", "title", "text", "is_truncated", "like_count", "collect_count", "comment_count", "share_count",
             "posted_at", "author_name", "author_id", "is_video", "video_url", "image_url"]
COMMENT_COLS = ["id", "text", "like_count", "posted_at", "ip_location", "author_name", "author_id"]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def positive(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="xhs-dl", description="Download Xiaohongshu (RedNote) notes and export data to CSV. "
                                 "Needs an EveryInfra API key in EVERYINFRA_API_KEY.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    save = argparse.ArgumentParser(add_help=False)
    save.add_argument("-o", "--out", default="xiaohongshu-downloader", help="folder for downloads (default: %(default)s)")
    save.add_argument("--jpg", action="store_true", help="also save a JPG copy of HEIF and WebP images (needs the jpg extra)")
    save.add_argument("--workers", type=positive, default=4, help="notes downloaded at the same time (default: %(default)s)")

    table = argparse.ArgumentParser(add_help=False)
    table.add_argument("--pages", type=positive, default=1, help="pages to read, one call each (default: %(default)s)")
    table.add_argument("--csv", help="write the rows to this CSV file")
    table.add_argument("--json", help="write the rows to this JSON file")

    d = sub.add_parser("download", parents=[save], help="save notes: images or video, text and counts")
    d.add_argument("links", nargs="*", help="note links, share links or note IDs")
    d.add_argument("-i", "--input", help="file with one link per line (failed.txt works too)")

    s = sub.add_parser("search", parents=[table, save], help="search notes by keyword")
    s.add_argument("keyword")
    s.add_argument("--sort", choices=["relevance", "newest", "most_liked"], default="relevance")
    s.add_argument("--download", action="store_true", help="also download every note found")

    c = sub.add_parser("comments", parents=[table], help="export the comments of a note")
    c.add_argument("link")
    c.add_argument("--sort", choices=["default", "newest", "most_liked"], default="default")

    u = sub.add_parser("user", parents=[table, save], help="export a creator's notes")
    u.add_argument("link", help="profile link or user ID")
    u.add_argument("--download", action="store_true", help="also download every note found")
    return ap


def collect(client: Client, action: str, params: dict, pages: int) -> list[dict]:
    """Read up to `pages` pages. If a later page fails, keep what was already paid for."""
    rows, seen = [], set()
    try:
        for n, page in enumerate(client.pages(action, params, pages), 1):
            fresh = [r for r in page if not r.get("id") or r["id"] not in seen]
            seen.update(r["id"] for r in fresh if r.get("id"))
            rows += fresh
            log(f"page {n}: {len(fresh)} rows")
    except ApiError as exc:
        if not rows:
            raise
        log(f"stopped early, keeping {len(rows)} rows: {exc}")
        client.incomplete = True
    return rows


def export(rows: list[dict], args, cols: list[str]) -> None:
    rows = [{k: v for k, v in r.items() if k != "next_page_token"} for r in rows]
    if args.csv:
        files.write_csv(Path(args.csv), rows, cols)
        log(f"{len(rows)} rows -> {args.csv}")
    if args.json:
        files.write_json(Path(args.json), rows)
        log(f"{len(rows)} rows -> {args.json}")
    if not args.csv and not args.json:
        for r in rows:
            text = " ".join((r.get("title") or r.get("text") or "").split())[:50]
            print(f"{r.get('like_count') or 0:>8}  {text}  {r.get('url') or r.get('author_name') or ''}")


def save_notes(client: Client, targets: list[str], args, hints: dict | None = None) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failed = notes.download_many(client, targets, out, args.workers, args.jpg, log, hints)
    report = out / "failed.txt"
    if failed:
        report.write_text("".join(f"{t}\t{' '.join(why.split())}\n" for t, why in failed), encoding="utf-8")
        log(f"{len(failed)} of {len(targets)} failed. Run again with: xhs-dl download -i {report} -o {out}")
    elif report.exists():
        report.unlink()
    return 1 if failed else 0


def run(args, client: Client) -> int:
    if args.cmd == "download":
        targets = notes.read_targets(args.links, args.input)
        if not targets:
            log("nothing to download: give a link or -i FILE")
            return 2
        return save_notes(client, targets, args)
    if args.cmd == "comments":
        export(collect(client, "comments", {"url": args.link, "sort": args.sort}, args.pages), args, COMMENT_COLS)
        return 0
    if args.cmd == "user":
        for profile in rows_of(client.call("profile", {"user_id": args.link}))[:1]:
            log(f"{profile.get('nickname')}: {profile.get('follower_count')} followers, {profile.get('post_count')} notes")
        rows = collect(client, "user_posts", {"user_id": args.link}, args.pages)
    else:
        rows = collect(client, "search", {"keyword": args.keyword, "sort": args.sort}, args.pages)
    export(rows, args, NOTE_COLS)
    if args.download and rows:
        hints = {r["id"]: r["video_url"] for r in rows if r.get("id") and r.get("video_url")}
        return save_notes(client, [r.get("url") or r["id"] for r in rows if r.get("url") or r.get("id")], args, hints)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if getattr(args, "jpg", False) and not (importlib.util.find_spec("pillow_heif") and importlib.util.find_spec("PIL")):
        log('--jpg needs the jpg extra: pipx install --force "xiaohongshu-downloader[jpg] @ git+https://github.com/everyinfra/xiaohongshu-downloader"')
        return 2
    client = None
    try:
        client = Client()
        code = run(args, client)
        return code or int(client.incomplete)
    except (ApiError, OSError) as exc:
        log(f"error: {exc}")
        return 1
    except KeyboardInterrupt:
        log("stopped. Run the same command again to continue")
        return 130
    finally:
        if client and client.calls:
            log(f"{client.calls} API call{'s' * (client.calls != 1)}, ${client.charged:.4f} charged")
