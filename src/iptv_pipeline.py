#!/usr/bin/env python3
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
MERGED_DIR = DATA_DIR / "merged"
NORMALIZED_DIR = DATA_DIR / "normalized"
VALIDATED_DIR = DATA_DIR / "validated"
REPORTS_DIR = DATA_DIR / "reports"
DASHBOARD_DIR = DATA_DIR / "dashboard"
DISCOVERY_DIR = DATA_DIR / "discovered"
PLAYLIST_DIR = ROOT / "playlists"
CURRENT_DIR = PLAYLIST_DIR / "current"
ARCHIVE_DIR = PLAYLIST_DIR / "archive"
PROFILE_CURRENT_DIR = CURRENT_DIR / "profiles"

USER_AGENT = os.environ.get(
    "IPTV_USER_AGENT",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
)
DEFAULT_TIMEOUT = int(os.environ.get("IPTV_TIMEOUT", "12"))
DEFAULT_WORKERS = int(os.environ.get("IPTV_WORKERS", "6"))
DEFAULT_VALIDATION_LIMIT = int(os.environ.get("VALIDATION_LIMIT", "0"))
DEFAULT_FETCH_TIMEOUT = int(os.environ.get("IPTV_FETCH_TIMEOUT", "45"))
DEFAULT_FETCH_WORKERS = int(os.environ.get("IPTV_FETCH_WORKERS", "16"))
DEFAULT_FETCH_RETRIES = int(os.environ.get("IPTV_FETCH_RETRIES", "1"))
DEFAULT_FETCH_LIMIT = int(os.environ.get("IPTV_FETCH_LIMIT", "0"))

URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
DISCOVERY_RE = re.compile(
    r"https?://[^\s\"'<>]+?(?:\.m3u8?|\.m3u|\.pls)(?:\?[^\s\"'<>]*)?", re.I
)
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
BLOCK_PATTERNS = [
    re.compile(r"token=\*\*\*", re.I),
    re.compile(r"example\.com", re.I),
    re.compile(r"localhost", re.I),
    re.compile(r"placeholder", re.I),
    re.compile(r"sample\s*stream", re.I),
    re.compile(r"test\s*stream", re.I),
]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return slug or "item"


def read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="ignore").splitlines()


def load_filters() -> list[re.Pattern[str]]:
    filters_file = CONFIG_DIR / "filters.txt"
    patterns: list[re.Pattern[str]] = []
    for line in read_lines(filters_file):
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        try:
            patterns.append(re.compile(raw, re.I))
        except re.error:
            patterns.append(re.compile(re.escape(raw), re.I))
    if not patterns:
        patterns = [
            re.compile(r"token=\*\*\*", re.I),
            re.compile(r"example\.com", re.I),
        ]
    return patterns


def load_allowlist() -> list[str]:
    allowlist_file = CONFIG_DIR / "source_allowlist.txt"
    hosts: list[str] = []
    for line in read_lines(allowlist_file):
        raw = line.strip().lower()
        if raw and not raw.startswith("#"):
            hosts.append(raw)
    return hosts


def host_allowed(host: str, allowlist: list[str] | None = None) -> bool:
    host = host.lower().strip(".")
    allowlist = allowlist if allowlist is not None else load_allowlist()
    if not allowlist:
        return True
    return any(host == allowed or host.endswith(f".{allowed}") for allowed in allowlist)


@dataclass(frozen=True)
class SourceSpec:
    name: str
    url: str
    group: str = "ungrouped"
    notes: str = ""
    mode: str = "fetch"


@dataclass
class Entry:
    source: str
    source_url: str
    source_group: str
    source_notes: str
    url: str
    title: str
    attrs: dict[str, str] = field(default_factory=dict)
    extra: list[str] = field(default_factory=list)
    raw_extinf: str = ""


def parse_source_line(line: str) -> SourceSpec | None:
    raw = line.strip()
    if not raw or raw.startswith("#"):
        return None
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 2 or not parts[1]:
        return None
    name = parts[0] or slugify(parts[1])
    url = parts[1]
    group = parts[2] if len(parts) > 2 and parts[2] else "ungrouped"
    notes = parts[3] if len(parts) > 3 else ""
    mode = parts[4] if len(parts) > 4 and parts[4] else "fetch"
    return SourceSpec(name=name, url=url, group=group, notes=notes, mode=mode)


def load_specs(path: Path) -> list[SourceSpec]:
    return [spec for line in read_lines(path) if (spec := parse_source_line(line))]


def default_seed_specs() -> list[SourceSpec]:
    return [
        SourceSpec(
            "iptv_org_repo",
            "https://github.com/iptv-org/iptv",
            "discovery",
            "repo principal do ecossistema iptv-org",
            "crawl",
        ),
        SourceSpec(
            "iptv_org_playlists",
            "https://github.com/iptv-org/iptv/blob/master/PLAYLISTS.md",
            "discovery",
            "indice oficial de playlists",
            "crawl",
        ),
        SourceSpec(
            "iptv_org_index",
            "https://iptv-org.github.io/iptv/index.m3u",
            "discovery",
            "playlist principal publicada",
            "fetch",
        ),
    ]


def load_seed_specs() -> list[SourceSpec]:
    seeds = load_specs(CONFIG_DIR / "discovery_seeds.txt")
    return seeds or default_seed_specs()


def latest_discovered_file() -> Path | None:
    if not DISCOVERY_DIR.exists():
        return None
    candidates = sorted(DISCOVERY_DIR.glob("*/discovered_sources.txt"))
    return candidates[-1] if candidates else None


def load_discovered_specs() -> list[SourceSpec]:
    latest = latest_discovered_file()
    return load_specs(latest) if latest else []


def load_all_fetch_specs() -> list[SourceSpec]:
    specs = load_specs(CONFIG_DIR / "sources.txt") + load_discovered_specs()
    seen: set[str] = set()
    result: list[SourceSpec] = []
    allowlist = load_allowlist()
    for spec in specs:
        host = urlparse(spec.url).netloc
        if host and not host_allowed(host, allowlist):
            continue
        if spec.url in seen:
            continue
        seen.add(spec.url)
        result.append(spec)
    return result


def http_text(url: str, timeout: int = 45) -> str:
    curl = shutil.which("curl")
    if curl:
        proc = subprocess.run(
            [
                curl,
                "-fsSL",
                "--compressed",
                "--retry",
                "3",
                "--retry-all-errors",
                "--connect-timeout",
                "15",
                "--max-time",
                str(timeout),
                "-A",
                USER_AGENT,
                url,
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return proc.stdout
        raise RuntimeError(
            (proc.stderr or proc.stdout or f"curl failed for {url}").strip()
        )

    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def download_file(
    url: str,
    target: Path,
    timeout: int = DEFAULT_FETCH_TIMEOUT,
    retries: int = DEFAULT_FETCH_RETRIES,
) -> tuple[bool, str, int]:
    ensure_parent(target)
    curl = shutil.which("curl")
    if curl:
        connect_timeout = max(5, min(20, timeout // 2 or 5))
        proc = subprocess.run(
            [
                curl,
                "-L",
                "-sS",
                "--compressed",
                "--retry",
                str(max(0, retries)),
                "--retry-all-errors",
                "--connect-timeout",
                str(connect_timeout),
                "--max-time",
                str(timeout),
                "-A",
                USER_AGENT,
                url,
                "-o",
                str(target),
                "-w",
                "%{http_code}\t%{size_download}\t%{content_type}",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            http_code, size_download, content_type = (
                proc.stdout.strip().split("\t") + ["", "", ""]
            )[0:3]
            return (
                True,
                f"http={http_code or '200'} type={content_type or 'unknown'}",
                int(size_download or 0),
            )
        target.unlink(missing_ok=True)
        return False, (proc.stderr or proc.stdout or "curl failed").strip(), 0

    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            target.write_bytes(data)
            return (
                True,
                f"http={getattr(resp, 'status', 200)} type={resp.headers.get_content_type()}",
                len(data),
            )
    except Exception as exc:
        target.unlink(missing_ok=True)
        return False, str(exc), 0


def parse_extinf(line: str) -> tuple[dict[str, str], str]:
    body = line[8:] if line.startswith("#EXTINF:") else line
    attrs = {k: v for k, v in ATTR_RE.findall(body)}
    title = body.split(",", 1)[1].strip() if "," in body else ""
    return attrs, title


def build_display_name(entry: Entry) -> str:
    title = (
        entry.title.strip() or urlparse(entry.url).path.rsplit("/", 1)[-1] or entry.url
    )
    parts = [title]
    group = entry.attrs.get("group-title") or entry.source_group
    if group and group.lower() not in title.lower():
        parts.append(group)
    if entry.source and entry.source.lower() not in title.lower():
        parts.append(entry.source)
    seen: list[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return " • ".join(seen)


def escape_attr(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', r"\"")


def render_extinf(entry: Entry, rich: bool = False) -> str:
    attrs = dict(entry.attrs)
    base_title = (
        entry.title.strip() or urlparse(entry.url).path.rsplit("/", 1)[-1] or entry.url
    )
    display = build_display_name(entry) if rich else base_title
    attrs.setdefault("tvg-name", display)
    attrs.setdefault("group-title", entry.source_group or "sem-grupo")
    attrs.setdefault("iptv-source", entry.source)
    attrs.setdefault("iptv-group", entry.source_group)
    attrs.setdefault("iptv-notes", entry.source_notes[:120])
    if "tvg-id" not in attrs:
        attrs["tvg-id"] = slugify(f"{entry.source}-{base_title}-{entry.source_group}")
    attr_text = " ".join(
        f'{k}="{escape_attr(v)}"' for k, v in sorted(attrs.items()) if v
    )
    return f"#EXTINF:-1 {attr_text},{display}".rstrip()


def parse_playlist_file(path: Path, source: SourceSpec | None = None) -> list[Entry]:
    source = source or SourceSpec(path.stem, str(path), path.parent.name)
    entries: list[Entry] = []
    pending_meta: list[str] = []
    pending_extinf = ""

    for raw in read_lines(path):
        line = raw.strip("\ufeff\r\n")
        if not line or line == "#EXTM3U":
            continue
        if line.startswith("#EXTINF:"):
            pending_extinf = line
            pending_meta.append(line)
            continue
        if (
            line.startswith("#EXTVLCOPT")
            or line.startswith("#KODIPROP")
            or line.startswith("#EXTGRP")
        ):
            pending_meta.append(line)
            continue
        if line.startswith("#"):
            pending_meta.append(line)
            continue
        if URL_RE.match(line):
            attrs, title = parse_extinf(pending_extinf)
            if not title:
                title = urlparse(line).path.rsplit("/", 1)[-1] or line
            derived_source = attrs.get("iptv-source") or source.name
            derived_group = (
                attrs.get("iptv-group") or attrs.get("group-title") or source.group
            )
            derived_notes = attrs.get("iptv-notes") or source.notes
            entries.append(
                Entry(
                    source=derived_source,
                    source_url=source.url,
                    source_group=derived_group,
                    source_notes=derived_notes,
                    url=line,
                    title=title,
                    attrs=attrs,
                    extra=[m for m in pending_meta if m != pending_extinf],
                    raw_extinf=pending_extinf,
                )
            )
            pending_meta = []
            pending_extinf = ""
        else:
            pending_meta = []
            pending_extinf = ""
    return entries


def entry_host(entry: Entry) -> str:
    return urlparse(entry.url).netloc.lower()


def entry_text_blob(entry: Entry) -> str:
    return " \n".join(
        [
            entry.source,
            entry.source_url,
            entry.source_group,
            entry.source_notes,
            entry.title,
            entry.url,
            entry.raw_extinf,
            " ".join(entry.extra),
            " ".join(f"{k}={v}" for k, v in sorted(entry.attrs.items())),
        ]
    ).lower()


def load_profiles() -> list[dict[str, Any]]:
    profiles_file = CONFIG_DIR / "profiles.json"
    if not profiles_file.exists():
        return []
    data = json.loads(profiles_file.read_text(encoding="utf-8"))
    return [item for item in data if isinstance(item, dict) and item.get("slug")]


def match_tokens(text: str, tokens: list[str]) -> bool:
    if not tokens:
        return True
    return any(token.lower() in text for token in tokens)


def profile_matches(entry: Entry, profile: dict[str, Any]) -> bool:
    text = entry_text_blob(entry)
    sources = {item.lower() for item in profile.get("sources", [])}
    groups = {item.lower() for item in profile.get("groups", [])}
    hosts = {item.lower() for item in profile.get("hosts", [])}
    include = [item.lower() for item in profile.get("include", [])]
    exclude = [item.lower() for item in profile.get("exclude", [])]

    if sources and entry.source.lower() not in sources:
        return False
    if groups and entry.source_group.lower() not in groups:
        return False
    if hosts and entry_host(entry) not in hosts:
        return False
    if include and not match_tokens(text, include):
        return False
    if exclude and any(token in text for token in exclude):
        return False
    return True


def entries_to_cards(entries: list[Entry], limit: int = 3000) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []
    for entry in entries[:limit]:
        cards.append(
            {
                "display": build_display_name(entry),
                "title": entry.title,
                "group": entry.source_group,
                "source": entry.source,
                "host": entry_host(entry),
                "url": entry.url,
            }
        )
    return cards


def iter_playlist_files(root: Path) -> Iterable[Path]:
    yield from sorted(p for p in root.rglob("*.m3u") if p.is_file())


def write_playlist(
    path: Path,
    entries: list[Entry],
    title: str,
    subtitle: str,
    rich_titles: bool = False,
    extra_comments: list[str] | None = None,
) -> None:
    ensure_parent(path)
    with path.open("w", encoding="utf-8") as fh:
        fh.write("#EXTM3U\n")
        fh.write(f"# GENERATED: {now_iso()}\n")
        fh.write(f"# TITLE: {title}\n")
        fh.write(f"# SUBTITLE: {subtitle}\n")
        for comment in extra_comments or []:
            fh.write(f"# {comment}\n")
        fh.write("\n")
        current_section = None
        for entry in entries:
            section = f"{entry.source_group} / {entry.source}"
            if section != current_section:
                fh.write(f"# === {section} ===\n")
                current_section = section
            for meta in entry.extra:
                if not meta.startswith("#EXTINF:"):
                    fh.write(f"{meta}\n")
            fh.write(render_extinf(entry, rich=rich_titles) + "\n")
            fh.write(entry.url + "\n\n")


def discover_sources(max_links: int = 500) -> dict:
    today = today_str()
    out_dir = DISCOVERY_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    discovered: dict[str, SourceSpec] = {}
    manifest: list[dict[str, object]] = []
    allowlist = load_allowlist()

    for seed in load_seed_specs():
        if not host_allowed(urlparse(seed.url).netloc, allowlist):
            manifest.append(
                {
                    "seed": seed.name,
                    "url": seed.url,
                    "status": "skipped",
                    "detail": "host fora da allowlist",
                    "found": 0,
                }
            )
            continue
        try:
            page = http_text(seed.url, timeout=60)
        except Exception as exc:
            manifest.append(
                {
                    "seed": seed.name,
                    "url": seed.url,
                    "status": "fail",
                    "detail": str(exc),
                    "found": 0,
                }
            )
            continue

        (out_dir / f"{slugify(seed.name)}.html").write_text(page, encoding="utf-8")
        found: set[str] = set()
        for match in DISCOVERY_RE.finditer(page):
            candidate = match.group(0).rstrip(').,;]}">')
            if candidate:
                found.add(candidate)
        for href in HREF_RE.findall(page):
            absolute = urljoin(seed.url, href)
            if re.search(r"\.(?:m3u8?|pls)(?:\?|$)", absolute, re.I):
                found.add(absolute)
        if len(found) > max_links:
            found = set(sorted(found)[:max_links])

        added = 0
        for idx, url in enumerate(sorted(found), 1):
            parsed = urlparse(url)
            if not parsed.scheme.startswith("http") or not host_allowed(
                parsed.netloc, allowlist
            ):
                continue
            lowered_url = url.lower()
            if "/xxx.m3u" in lowered_url or "nsfw" in lowered_url:
                continue
            if url in discovered:
                continue
            discovered[url] = SourceSpec(
                name=f"disc_{slugify(seed.name)}_{idx:03d}",
                url=url,
                group=seed.group or "discovered",
                notes=f"seed={seed.name};host={urlparse(url).netloc}",
                mode="fetch",
            )
            added += 1

        manifest.append(
            {"seed": seed.name, "url": seed.url, "status": "ok", "found": added}
        )

    discovered_file = out_dir / "discovered_sources.txt"
    with discovered_file.open("w", encoding="utf-8") as fh:
        fh.write("# name|url|group|notes|mode\n")
        for spec in sorted(discovered.values(), key=lambda s: (s.group, s.name, s.url)):
            fh.write(f"{spec.name}|{spec.url}|{spec.group}|{spec.notes}|{spec.mode}\n")

    latest = DISCOVERY_DIR / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    (latest / "discovered_sources.txt").write_text(
        discovered_file.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "today": today,
        "seeds": len(load_seed_specs()),
        "discovered": len(discovered),
        "output": str(discovered_file),
    }


def fetch_one_source(spec: SourceSpec, out_dir: Path, timeout: int) -> dict[str, object]:
    target = out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"
    ok, detail, size = download_file(spec.url, target, timeout=timeout)
    entry: dict[str, object] = {
        "name": spec.name,
        "group": spec.group,
        "url": spec.url,
        "file": str(target),
        "status": "ok" if ok and size > 0 else "fail",
        "bytes": size,
        "detail": detail,
        "mode": spec.mode,
    }
    if ok and target.exists():
        entry["lines"] = sum(
            1 for _ in target.open("r", encoding="utf-8", errors="ignore")
        )
    else:
        entry["lines"] = 0
    return entry


def fetch_sources(
    timeout: int = DEFAULT_FETCH_TIMEOUT,
    workers: int = DEFAULT_FETCH_WORKERS,
    progress_every: int = 25,
    limit: int = DEFAULT_FETCH_LIMIT,
) -> dict:
    today = today_str()
    out_dir = RAW_DIR / today
    report_dir = REPORTS_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    specs = load_all_fetch_specs()
    if limit > 0:
        specs = specs[:limit]
    manifest: list[dict[str, object] | None] = [None] * len(specs)
    ok_seen = 0
    fail_seen = 0
    total = len(specs)

    print(
        f"[fetch] total={total} workers={workers} timeout={timeout}",
        file=sys.stderr,
        flush=True,
    )
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map = {
            pool.submit(fetch_one_source, spec, out_dir, timeout): (idx, spec)
            for idx, spec in enumerate(specs)
        }
        for checked, fut in enumerate(cf.as_completed(future_map), 1):
            idx, spec = future_map[fut]
            try:
                entry = fut.result()
            except Exception as exc:
                entry = {
                    "name": spec.name,
                    "group": spec.group,
                    "url": spec.url,
                    "file": str(out_dir / slugify(spec.group) / f"{slugify(spec.name)}.m3u"),
                    "status": "fail",
                    "bytes": 0,
                    "detail": f"exception: {exc}",
                    "mode": spec.mode,
                    "lines": 0,
                }
            manifest[idx] = entry
            if entry["status"] == "ok":
                ok_seen += 1
            else:
                fail_seen += 1
            if progress_every > 0 and (
                checked == 1 or checked % progress_every == 0 or checked == total
            ):
                pct = round((checked / max(1, total)) * 100, 2)
                print(
                    f"[fetch] {checked}/{total} ({pct}%) ok={ok_seen} fail={fail_seen} last={entry['name']}",
                    file=sys.stderr,
                    flush=True,
                )

    complete_manifest = [item for item in manifest if item is not None]

    report_stem = "fetch" if limit <= 0 else f"fetch-limit-{limit}"
    (report_dir / f"{report_stem}.json").write_text(
        json.dumps(complete_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (report_dir / f"{report_stem}.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(
            ["name", "group", "status", "lines", "bytes", "url", "file", "detail"]
        )
        for item in complete_manifest:
            writer.writerow(
                [
                    item["name"],
                    item["group"],
                    item["status"],
                    item["lines"],
                    item["bytes"],
                    item["url"],
                    item["file"],
                    str(item["detail"]).replace("\t", " "),
                ]
            )

    return {
        "today": today,
        "total": len(complete_manifest),
        "ok": sum(1 for m in complete_manifest if m["status"] == "ok"),
        "fail": sum(1 for m in complete_manifest if m["status"] != "ok"),
        "workers": workers,
        "timeout": timeout,
        "limit": limit,
        "output": str(out_dir),
    }


def merge_playlists(input_root: Path | None = None) -> dict:
    today = today_str()
    input_root = input_root or (RAW_DIR / today)
    out_dir = MERGED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)

    files = list(iter_playlist_files(input_root)) if input_root.exists() else []
    entries: list[Entry] = []
    seen: set[str] = set()
    file_stats: list[dict[str, object]] = []

    for file in files:
        parsed = parse_playlist_file(
            file,
            SourceSpec(file.stem, str(file), file.parent.name, "raw download", "fetch"),
        )
        kept = 0
        for entry in parsed:
            if entry.url in seen:
                continue
            seen.add(entry.url)
            entries.append(entry)
            kept += 1
        file_stats.append({"file": str(file), "parsed": len(parsed), "kept": kept})

    entries.sort(key=lambda e: (e.source_group, e.source, e.title.lower(), e.url))
    master_current = CURRENT_DIR / "master.m3u"
    write_playlist(
        master_current,
        entries,
        "IPTV Master",
        "Lista unificada com metadados preservados",
        rich_titles=False,
    )
    write_playlist(
        out_dir / "master.m3u",
        entries,
        "IPTV Master",
        "Lista unificada com metadados preservados",
        rich_titles=False,
        extra_comments=[f"INPUT_ROOT: {input_root}"],
    )

    report = {
        "today": today,
        "files": len(files),
        "entries": len(entries),
        "source_files": file_stats,
        "output": str(master_current),
    }
    (report_dir := REPORTS_DIR / today).mkdir(parents=True, exist_ok=True)
    (report_dir / "merge.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (report_dir / "merged.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow(["source_group", "source", "title", "url"])
        for e in entries:
            writer.writerow([e.source_group, e.source, e.title, e.url])
    return report


def normalize_playlist(input_file: Path | None = None) -> dict:
    today = today_str()
    input_file = input_file or (CURRENT_DIR / "master.m3u")
    if not input_file.exists():
        raise FileNotFoundError(f"playlist nao encontrada: {input_file}")

    patterns = load_filters()
    entries = parse_playlist_file(
        input_file,
        SourceSpec(input_file.stem, str(input_file), "current", "master", "merge"),
    )
    seen: set[str] = set()
    normalized: list[Entry] = []
    dropped = 0

    for entry in entries:
        text = "\n".join(
            [entry.url, entry.title, entry.raw_extinf, entry.source, entry.source_group]
        )
        if any(p.search(text) for p in patterns) or any(
            p.search(text) for p in BLOCK_PATTERNS
        ):
            dropped += 1
            continue
        if entry.url in seen:
            dropped += 1
            continue
        seen.add(entry.url)
        entry.attrs.setdefault("group-title", entry.source_group or "sem-grupo")
        entry.attrs.setdefault("tvg-name", entry.title)
        entry.extra = [
            m
            for m in entry.extra
            if m.startswith("#EXTVLCOPT") or m.startswith("#KODIPROP")
        ]
        normalized.append(entry)

    normalized.sort(key=lambda e: (e.source_group, e.source, e.title.lower(), e.url))
    normalized_current = CURRENT_DIR / "normalized.m3u"
    out_dir = NORMALIZED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    write_playlist(
        normalized_current,
        normalized,
        "IPTV Normalized",
        "Lista organizada com nomes ricos e filtros aplicados",
        rich_titles=True,
    )
    write_playlist(
        out_dir / "normalized.m3u",
        normalized,
        "IPTV Normalized",
        "Lista organizada com nomes ricos e filtros aplicados",
        rich_titles=True,
        extra_comments=[f"INPUT: {input_file}", f"DROPPED: {dropped}"],
    )

    report = {
        "today": today,
        "input": str(input_file),
        "output": str(normalized_current),
        "entries_in": len(entries),
        "entries_out": len(normalized),
        "dropped": dropped,
        "unique_urls": len(seen),
    }
    (REPORTS_DIR / today / "normalize.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def validate_stream(url: str, timeout: int, user_agent: str) -> tuple[bool, str]:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            proc = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-user_agent",
                    user_agent,
                    "-i",
                    url,
                    "-t",
                    "2",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            detail = (proc.stderr or proc.stdout or "ok").strip().replace("\n", " | ")
            return proc.returncode == 0, detail[:500]
        except subprocess.TimeoutExpired:
            return False, "timeout"

    curl = shutil.which("curl")
    if curl:
        try:
            proc = subprocess.run(
                [
                    curl,
                    "-L",
                    "-sS",
                    "--max-time",
                    str(timeout),
                    "-A",
                    user_agent,
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    url,
                ],
                capture_output=True,
                text=True,
                timeout=timeout + 3,
            )
            code = (proc.stdout or "").strip()
            return code.startswith("2") or code.startswith("3"), f"http={code or '000'}"
        except subprocess.TimeoutExpired:
            return False, "timeout"

    return False, "ffmpeg/curl indisponiveis"


def validate_playlist(
    input_file: Path | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    workers: int = DEFAULT_WORKERS,
    limit: int = DEFAULT_VALIDATION_LIMIT,
    progress_every: int = 50,
) -> dict:
    today = today_str()
    input_file = input_file or (CURRENT_DIR / "normalized.m3u")
    if not input_file.exists():
        input_file = CURRENT_DIR / "master.m3u"
    if not input_file.exists():
        raise FileNotFoundError(f"playlist nao encontrada: {input_file}")

    entries = parse_playlist_file(
        input_file,
        SourceSpec(
            input_file.stem, str(input_file), "normalized", "validate", "validate"
        ),
    )
    if limit > 0:
        entries = entries[:limit]

    results: list[tuple[Entry, bool, str]] = []
    valid_seen = 0
    total_entries = len(entries)
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_map = {
            pool.submit(validate_stream, entry.url, timeout, USER_AGENT): entry
            for entry in entries
        }
        for checked, fut in enumerate(cf.as_completed(future_map), 1):
            entry = future_map[fut]
            try:
                ok, detail = fut.result()
            except Exception as exc:
                ok, detail = False, f"exception: {exc}"
            if ok:
                valid_seen += 1
            results.append((entry, ok, detail))
            if progress_every > 0 and (checked == 1 or checked % progress_every == 0 or checked == total_entries):
                pct = round((checked / max(1, total_entries)) * 100, 2)
                print(
                    f"[validate] {checked}/{total_entries} ({pct}%) valid={valid_seen} invalid={checked - valid_seen}",
                    file=sys.stderr,
                    flush=True,
                )

    results.sort(
        key=lambda item: (
            item[0].source_group,
            item[0].source,
            item[0].title.lower(),
            item[0].url,
        )
    )
    valid = [entry for entry, ok, _ in results if ok]
    invalid = [entry for entry, ok, _ in results if not ok]

    source_total: dict[str, int] = {}
    source_ok: dict[str, int] = {}
    source_score: dict[str, float] = {}
    for entry, ok, _ in results:
        source_total[entry.source] = source_total.get(entry.source, 0) + 1
        if ok:
            source_ok[entry.source] = source_ok.get(entry.source, 0) + 1

    for entry in entries:
        total = max(1, source_total.get(entry.source, 0))
        ok_count = source_ok.get(entry.source, 0)
        richness = min(10.0, len(entry.attrs) * 0.5 + len(entry.extra) * 0.2)
        source_score[entry.source] = round((ok_count / total) * 100 + richness, 2)

    ranked_valid = sorted(
        valid,
        key=lambda e: (
            -source_score.get(e.source, 0.0),
            e.source_group,
            e.source,
            e.title.lower(),
            e.url,
        ),
    )

    validated_current = CURRENT_DIR / "functional.m3u"
    out_dir = VALIDATED_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    write_playlist(
        validated_current,
        ranked_valid,
        "IPTV Functional",
        "Playlist validada, enriquecida e ranqueada",
        rich_titles=True,
    )
    write_playlist(
        out_dir / "functional.m3u",
        ranked_valid,
        "IPTV Functional",
        "Playlist validada, enriquecida e ranqueada",
        rich_titles=True,
        extra_comments=[
            f"INPUT: {input_file}",
            f"TIMEOUT: {timeout}",
            f"WORKERS: {workers}",
        ],
    )

    ranking_rows = []
    for source, total in sorted(
        source_total.items(),
        key=lambda kv: (-source_ok.get(kv[0], 0) / max(1, kv[1]), -kv[1], kv[0]),
    ):
        valid_count = source_ok.get(source, 0)
        failure_count = total - valid_count
        success = round((valid_count / total) * 100, 2) if total else 0.0
        ranking_rows.append(
            {
                "source": source,
                "total": total,
                "valid": valid_count,
                "invalid": failure_count,
                "success_rate": success,
                "score": source_score.get(source, 0.0),
            }
        )

    report = {
        "today": today,
        "input": str(input_file),
        "output": str(validated_current),
        "total_checked": len(results),
        "valid": len(valid),
        "invalid": len(invalid),
        "timeout": timeout,
        "workers": workers,
        "source_ranking": ranking_rows,
        "invalid_samples": [e.url for e in invalid[:50]],
    }
    (REPORTS_DIR / today / "validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (REPORTS_DIR / today / "ranking.csv").open(
        "w", encoding="utf-8", newline=""
    ) as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["source", "total", "valid", "invalid", "success_rate", "score"]
        )
        for row in ranking_rows:
            writer.writerow(
                [
                    row["source"],
                    row["total"],
                    row["valid"],
                    row["invalid"],
                    row["success_rate"],
                    row["score"],
                ]
            )
    return report


def resolve_profile_input(profile: dict[str, Any]) -> Path:
    if profile.get("prefer_validated") and (CURRENT_DIR / "functional.m3u").exists():
        validation_path = REPORTS_DIR / today_str() / "validation.json"
        normalize_path = REPORTS_DIR / today_str() / "normalize.json"
        if validation_path.exists() and normalize_path.exists():
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
            normalize = json.loads(normalize_path.read_text(encoding="utf-8"))
            if validation.get("total_checked", 0) >= normalize.get("entries_out", 0):
                return CURRENT_DIR / "functional.m3u"
        elif not (CURRENT_DIR / "normalized.m3u").exists():
            return CURRENT_DIR / "functional.m3u"
    if (CURRENT_DIR / "normalized.m3u").exists():
        return CURRENT_DIR / "normalized.m3u"
    return CURRENT_DIR / "master.m3u"


def build_profiles() -> dict:
    today = today_str()
    profiles = load_profiles()
    PROFILE_CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    out_dir = ARCHIVE_DIR / today / "profiles"
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, Any]] = []
    for profile in profiles:
        slug = slugify(str(profile["slug"]))
        input_file = resolve_profile_input(profile)
        if not input_file.exists():
            manifest.append(
                {
                    "slug": slug,
                    "title": profile.get("title", slug),
                    "status": "missing-input",
                    "input": str(input_file),
                    "entries": 0,
                }
            )
            continue

        entries = parse_playlist_file(
            input_file,
            SourceSpec(input_file.stem, str(input_file), "profile", slug, "profile"),
        )
        matched = []
        for entry in entries:
            if not profile_matches(entry, profile):
                continue
            entry.extra = [
                item
                for item in entry.extra
                if item.startswith("#EXTVLCOPT") or item.startswith("#KODIPROP")
            ]
            matched.append(entry)
        max_entries = int(profile.get("max_entries", 0) or 0)
        if max_entries > 0:
            matched = matched[:max_entries]

        title = str(profile.get("title", slug))
        description = str(
            profile.get("description", "Playlist personalizada gerada pelo workspace")
        )
        current_path = PROFILE_CURRENT_DIR / f"{slug}.m3u"
        archive_path = out_dir / f"{slug}.m3u"
        write_playlist(current_path, matched, title, description, rich_titles=True)
        write_playlist(
            archive_path,
            matched,
            title,
            description,
            rich_titles=True,
            extra_comments=[f"PROFILE: {slug}", f"INPUT: {input_file}"],
        )
        manifest.append(
            {
                "slug": slug,
                "title": title,
                "description": description,
                "input": str(input_file),
                "entries": len(matched),
                "output": str(current_path),
            }
        )

    report = {
        "today": today,
        "profiles": manifest,
        "output_dir": str(PROFILE_CURRENT_DIR),
        "count": len(manifest),
    }
    (REPORTS_DIR / today).mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / today / "profiles.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def build_stats() -> dict:
    today = today_str()
    fetch_path = REPORTS_DIR / today / "fetch.json"
    merge_path = REPORTS_DIR / today / "merge.json"
    normalize_path = REPORTS_DIR / today / "normalize.json"
    validation_path = REPORTS_DIR / today / "validation.json"
    profiles_path = REPORTS_DIR / today / "profiles.json"

    def load_json(path: Path, default):
        return (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
        )

    stats = {
        "today": today,
        "fetch": load_json(fetch_path, []),
        "merge": load_json(merge_path, {}),
        "normalize": load_json(normalize_path, {}),
        "validation": load_json(validation_path, {}),
        "profiles": load_json(profiles_path, {}),
    }
    stats["metrics"] = {
        "sources_total": len(load_all_fetch_specs()),
        "raw_files": (
            len(list((RAW_DIR / today).rglob("*.m3u")))
            if (RAW_DIR / today).exists()
            else 0
        ),
        "merged_entries": stats["merge"].get("entries", 0),
        "normalized_entries": stats["normalize"].get("entries_out", 0),
        "validated_entries": stats["validation"].get("valid", 0),
        "checked_entries": stats["validation"].get("total_checked", 0),
        "profiles_total": len(stats["profiles"].get("profiles", [])),
    }
    return stats


def search_entries(
    query: str, input_file: Path | None = None, limit: int = 50
) -> list[dict[str, str]]:
    input_file = input_file or (CURRENT_DIR / "normalized.m3u")
    if not input_file.exists():
        input_file = CURRENT_DIR / "master.m3u"
    if not input_file.exists():
        return []
    q = query.strip().lower()
    matches: list[dict[str, str]] = []
    for entry in parse_playlist_file(
        input_file,
        SourceSpec(input_file.stem, str(input_file), "search", "search", "search"),
    ):
        hay = " \n".join(
            [
                entry.source,
                entry.source_group,
                entry.title,
                entry.url,
                entry.source_notes,
                entry.raw_extinf,
            ]
        ).lower()
        if q in hay:
            matches.append(
                {
                    "source_group": entry.source_group,
                    "source": entry.source,
                    "title": entry.title,
                    "url": entry.url,
                    "display": build_display_name(entry),
                }
            )
        if len(matches) >= limit:
            break
    return matches


def render_dashboard(stats: dict | None = None) -> Path:
    stats = stats or build_stats()
    validation = stats.get("validation", {})
    ranking = validation.get("source_ranking", [])
    metrics = stats.get("metrics", {})
    fetch_rows = stats.get("fetch", [])
    profiles = stats.get("profiles", {}).get("profiles", [])
    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    path = DASHBOARD_DIR / "index.html"

    library_path = CURRENT_DIR / "functional.m3u"
    library_label = "functional.m3u"
    if not library_path.exists():
        library_path = CURRENT_DIR / "normalized.m3u"
        library_label = "normalized.m3u"
    if not library_path.exists():
        library_path = CURRENT_DIR / "master.m3u"
        library_label = "master.m3u"
    entries = (
        parse_playlist_file(
            library_path,
            SourceSpec(
                library_path.stem,
                str(library_path),
                "dashboard",
                "dashboard",
                "dashboard",
            ),
        )
        if library_path.exists()
        else []
    )

    payload = {
        "generated_at": now_iso(),
        "workspace": str(ROOT),
        "library": {
            "path": str(library_path),
            "label": library_label,
            "entries": len(entries),
        },
        "metrics": metrics,
        "validation": validation,
        "profiles": profiles,
        "ranking": ranking[:25],
        "fetch": fetch_rows[:18],
        "entries": entries_to_cards(entries, limit=3000),
    }
    payload_json = json.dumps(payload, ensure_ascii=False)
    payload_b64 = base64.b64encode(payload_json.encode("utf-8")).decode("ascii")

    html_text = f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>IPTV Control Room</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Chivo:wght@400;700;900&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root {{
  --bg: oklch(92% 0.027 82);
  --paper: oklch(98% 0.018 78);
  --paper-2: oklch(95% 0.026 78);
  --ink: oklch(18% 0.015 58);
  --muted: oklch(45% 0.028 64);
  --line: color-mix(in oklch, var(--ink) 15%, transparent);
  --line-strong: color-mix(in oklch, var(--ink) 28%, transparent);
  --accent: oklch(51% 0.128 42);
  --accent-strong: oklch(39% 0.126 38);
  --signal: oklch(70% 0.116 82);
  --olive: oklch(36% 0.055 125);
  --good: oklch(45% 0.09 145);
  --bad: oklch(45% 0.12 25);
  --shadow: 0 28px 80px rgba(71, 51, 27, 0.14);
  --shadow-tight: 0 12px 30px rgba(71, 51, 27, 0.10);
  --radius-xl: 30px;
  --radius-lg: 22px;
  --radius-md: 14px;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  min-height: 100%;
  background:
    radial-gradient(circle at 14% -10%, color-mix(in oklch, var(--accent) 18%, transparent), transparent 30%),
    radial-gradient(circle at 88% 8%, color-mix(in oklch, var(--signal) 20%, transparent), transparent 28%),
    linear-gradient(180deg, oklch(96% 0.019 82) 0%, var(--bg) 48%, oklch(89% 0.025 82) 100%);
  color: var(--ink);
  font-family: "IBM Plex Sans", sans-serif;
  text-rendering: geometricPrecision;
}}
body::before {{
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background:
    linear-gradient(90deg, rgba(22,18,15,0.038) 1px, transparent 1px),
    linear-gradient(rgba(22,18,15,0.026) 1px, transparent 1px);
  background-size: 64px 64px, 16px 16px;
  mask-image: linear-gradient(180deg, rgba(0,0,0,0.38), transparent 78%);
}}
body::after {{
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(90deg, transparent, rgba(255,250,241,0.25), transparent);
  mix-blend-mode: soft-light;
}}
a {{ color: inherit; }}
button, input, select {{ font: inherit; }}
.shell {{
  width: min(1680px, calc(100vw - clamp(18px, 4vw, 56px)));
  margin: clamp(18px, 3vw, 38px) auto 42px;
  position: relative;
}}
.hero {{
  border: 1px solid var(--line);
  background:
    linear-gradient(135deg, rgba(255,250,241,0.98), rgba(245,235,216,0.94) 55%, rgba(229,204,169,0.72)),
    radial-gradient(circle at 78% 18%, color-mix(in oklch, var(--accent) 18%, transparent), transparent 32%);
  box-shadow: var(--shadow);
  border-radius: var(--radius-xl);
  padding: clamp(22px, 3vw, 38px);
  overflow: hidden;
  position: relative;
  isolation: isolate;
  animation: panelIn 520ms cubic-bezier(.16, 1, .3, 1) both;
}}
.hero::after {{
  content: "";
  position: absolute;
  inset: 18px;
  border: 1px solid rgba(22,18,15,0.055);
  border-radius: calc(var(--radius-xl) - 8px);
  pointer-events: none;
  z-index: -1;
}}
.hero::before {{
  content: "";
  position: absolute;
  right: clamp(18px, 4vw, 64px);
  top: clamp(18px, 4vw, 64px);
  width: min(34vw, 430px);
  height: 8px;
  background: repeating-linear-gradient(90deg, var(--accent) 0 22px, transparent 22px 34px);
  opacity: .72;
}}
.eyebrow {{
  display: inline-flex;
  align-items: center;
  gap: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-size: 11px;
  color: var(--accent-strong);
  font-weight: 900;
}}
.eyebrow::before {{
  content: "";
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--good);
  box-shadow: 0 0 0 6px color-mix(in oklch, var(--good) 16%, transparent);
}}
.hero-grid {{
  display: grid;
  grid-template-columns: minmax(0, 1.04fr) minmax(360px, 0.8fr);
  gap: clamp(24px, 4vw, 58px);
  align-items: end;
}}
.hero h1 {{
  font-family: "Chivo", sans-serif;
  font-size: clamp(40px, 5vw, 76px);
  line-height: 0.92;
  letter-spacing: -0.065em;
  margin: clamp(12px, 1.6vw, 18px) 0 14px;
  max-width: 19ch;
}}
.lede {{
  max-width: 70ch;
  color: var(--muted);
  line-height: 1.65;
  margin: 0;
  font-size: clamp(14px, 1.1vw, 16px);
}}
.stat-ribbon {{
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  padding: 10px;
  border: 1px solid rgba(22,18,15,0.10);
  border-radius: 26px;
  background: rgba(255,250,241,0.48);
  backdrop-filter: blur(10px);
}}
.stat {{
  min-height: 92px;
  display: grid;
  align-content: space-between;
  background: color-mix(in oklch, var(--paper) 86%, transparent);
  border: 1px solid rgba(22,18,15,0.09);
  border-radius: 18px;
  padding: 16px;
  position: relative;
  overflow: hidden;
}}
.stat::before {{
  content: "";
  position: absolute;
  left: 0;
  top: 14px;
  bottom: 14px;
  width: 4px;
  border-radius: 999px;
  background: var(--accent);
}}
.stat b {{
  display: block;
  font-family: "Chivo", sans-serif;
  font-size: clamp(26px, 4vw, 48px);
  letter-spacing: -0.045em;
  margin-bottom: 4px;
}}
.stat span {{
  color: var(--muted);
  font-size: 12px;
  line-height: 1.35;
}}
.meta-line {{
  margin-top: 16px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  color: var(--muted);
  font-size: 12px;
}}
.meta-line span {{
  border: 1px solid rgba(22,18,15,0.08);
  background: rgba(255,250,241,0.45);
  border-radius: 999px;
  padding: 7px 10px;
}}
.main-grid {{
  display: grid;
  grid-template-columns: minmax(330px, 420px) minmax(0, 1fr);
  gap: clamp(18px, 2.4vw, 30px);
  margin-top: clamp(18px, 2.8vw, 34px);
  align-items: start;
}}
.panel {{
  background: color-mix(in oklch, var(--paper) 91%, transparent);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  padding: clamp(16px, 1.8vw, 24px);
  box-shadow: var(--shadow-tight);
  animation: panelIn 520ms cubic-bezier(.16, 1, .3, 1) both;
}}
.panel h2, .panel h3 {{
  font-family: "Chivo", sans-serif;
  margin: 0 0 8px;
  letter-spacing: -0.035em;
}}
.panel h2 {{ font-size: clamp(22px, 2vw, 30px); }}
.panel h3 {{ font-size: 16px; }}
.panel > .panel {{
  background: rgba(255,250,241,0.45);
  box-shadow: none;
  border-style: dashed;
}}
.stack {{
  display: grid;
  gap: clamp(14px, 1.7vw, 22px);
}}
aside.panel {{
  position: sticky;
  top: 18px;
  max-height: calc(100vh - 36px);
  overflow: auto;
}}
.controls {{
  display: grid;
  gap: 11px;
}}
.controls input, .controls select {{
  width: 100%;
  border: 1px solid var(--line);
  background: rgba(255,250,241,0.82);
  border-radius: 16px;
  padding: 13px 14px;
  color: var(--ink);
  outline: none;
  transition: border-color 160ms ease, box-shadow 160ms ease, background 160ms ease;
}}
.controls input:focus, .controls select:focus {{
  border-color: var(--accent);
  box-shadow: 0 0 0 4px color-mix(in oklch, var(--accent) 15%, transparent);
  background: var(--paper);
}}
.profile-strip {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}}
.profile-chip {{
  border: 1px solid var(--line);
  background: rgba(255,250,241,0.55);
  border-radius: 999px;
  padding: 8px 13px;
  cursor: pointer;
  transition: transform 180ms ease, background 180ms ease, border-color 180ms ease, color 180ms ease;
}}
.profile-chip:hover, .profile-chip.active {{
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
  transform: translateY(-2px);
}}
.library-head {{
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: end;
  margin-bottom: 14px;
}}
.muted {{ color: var(--muted); }}
.list {{
  display: grid;
  gap: 8px;
  max-height: min(52vh, 620px);
  overflow: auto;
  padding-right: 6px;
  scrollbar-width: thin;
  scrollbar-color: var(--accent) transparent;
}}
.entry {{
  border: 1px solid rgba(22,18,15,0.075);
  border-radius: 17px;
  padding: 13px 14px;
  background: rgba(255,250,241,0.64);
  cursor: pointer;
  transition: transform 180ms ease, border-color 180ms ease, background 180ms ease, box-shadow 180ms ease;
}}
.entry:hover, .entry.active {{
  transform: translateY(-2px);
  border-color: color-mix(in oklch, var(--accent) 55%, transparent);
  background: color-mix(in oklch, var(--signal) 18%, var(--paper));
  box-shadow: 0 10px 28px rgba(71,51,27,0.08);
}}
.entry strong {{
  display: block;
  font-size: 14px;
  line-height: 1.32;
  letter-spacing: -0.01em;
}}
.micro {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin-top: 8px;
  color: var(--muted);
  font-size: 11px;
}}
.badge {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: 999px;
  border: 1px solid rgba(22,18,15,0.08);
  padding: 4px 8px;
  background: rgba(255,250,241,0.72);
  white-space: nowrap;
}}
.player-shell {{
  display: grid;
  gap: 14px;
  background:
    linear-gradient(180deg, color-mix(in oklch, var(--paper) 95%, transparent), color-mix(in oklch, var(--paper-2) 92%, transparent)),
    radial-gradient(circle at 100% 0%, color-mix(in oklch, var(--accent) 12%, transparent), transparent 30%);
  position: relative;
  overflow: hidden;
}}
.player-shell::before {{
  content: "LIVE";
  position: absolute;
  right: 24px;
  top: 22px;
  font-family: "Chivo", sans-serif;
  font-size: 11px;
  letter-spacing: .18em;
  color: var(--accent-strong);
  border: 1px solid color-mix(in oklch, var(--accent) 42%, transparent);
  border-radius: 999px;
  padding: 6px 9px 5px;
  background: rgba(255,250,241,.62);
}}
.video-wrap {{
  background:
    radial-gradient(circle at 50% 15%, rgba(255,255,255,.08), transparent 34%),
    #0f0d0b;
  border-radius: 24px;
  overflow: hidden;
  position: relative;
  height: clamp(320px, 31vw, 520px);
  min-height: 0;
  border: 1px solid rgba(22,18,15,0.20);
  box-shadow: inset 0 0 0 1px rgba(255,255,255,0.08), 0 22px 55px rgba(34,24,14,0.20);
}}
video {{
  width: 100%;
  height: 100%;
  background: #0f0d0b;
  display: block;
  object-fit: contain;
}}
.video-empty {{
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  text-align: center;
  padding: 24px;
  color: rgba(255,250,241,0.78);
  font-size: clamp(15px, 1.3vw, 19px);
}}
.action-row {{
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
  align-items: center;
}}
.action-row button, .action-row a {{
  text-decoration: none;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  padding: 10px 14px;
  cursor: pointer;
  background: rgba(255,250,241,0.55);
  color: var(--ink);
  transition: transform 160ms ease, background 160ms ease, color 160ms ease, border-color 160ms ease;
}}
.action-row .primary {{
  background: var(--ink);
  color: var(--paper);
  border-color: var(--ink);
  padding-inline: 18px;
}}
.action-row button:hover, .action-row a:hover {{
  transform: translateY(-2px);
  border-color: var(--accent);
}}
.action-row button:disabled {{
  cursor: not-allowed;
  opacity: .42;
  transform: none;
}}
.insight-grid {{
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: clamp(18px, 2.4vw, 30px);
  margin-top: clamp(18px, 2.8vw, 34px);
}}
table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}}
th, td {{
  text-align: left;
  padding: 9px 8px 9px 0;
  border-bottom: 1px solid rgba(22,18,15,0.08);
  vertical-align: top;
}}
th {{
  color: var(--muted);
  font-weight: 700;
  letter-spacing: .04em;
  text-transform: uppercase;
  font-size: 10px;
}}
.footer-note {{
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
  border-left: 3px solid var(--accent);
  padding-left: 10px;
}}
code {{
  font-family: "IBM Plex Sans", sans-serif;
  background: color-mix(in oklch, var(--ink) 7%, transparent);
  border-radius: 7px;
  padding: 2px 5px;
}}
@keyframes panelIn {{
  from {{ opacity: 0; transform: translateY(14px); }}
  to {{ opacity: 1; transform: translateY(0); }}
}}
@media (max-width: 1100px) {{
  .hero-grid, .main-grid, .insight-grid {{
    grid-template-columns: 1fr;
  }}
  aside.panel {{
    position: relative;
    top: auto;
    max-height: none;
  }}
  .hero h1 {{ max-width: 14ch; }}
}}
@media (max-width: 720px) {{
  .shell {{ width: min(100% - 22px, 1680px); margin-top: 12px; }}
  .hero {{ padding: 22px; border-radius: 24px; }}
  .hero::before {{ display: none; }}
  .hero h1 {{ font-size: clamp(42px, 15vw, 72px); max-width: 11ch; }}
  .stat-ribbon {{ grid-template-columns: 1fr 1fr; padding: 6px; }}
  .stat {{ min-height: 92px; padding: 12px; }}
  .library-head {{ align-items: start; flex-direction: column; }}
  .video-wrap {{ min-height: 220px; }}
  .action-row button, .action-row a {{ flex: 1 1 auto; text-align: center; }}
}}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ transition: none !important; animation: none !important; scroll-behavior: auto !important; }}
}}
</style>
</head>
<body>
<div class="shell">
  <section class="hero">
    <div class="hero-grid">
      <div>
        <div class="eyebrow">Broadcast Control Room</div>
        <h1>Controle de sinal. Playback imediato.</h1>
        <p class="lede">A biblioteca abaixo usa <strong>{html.escape(library_label)}</strong> como base ativa, cruza os sinais de fetch, validacao e perfis, e entrega uma sala de controle local para busca, triagem e playback rapido.</p>
        <div class="meta-line">
          <span>Workspace: <code>{html.escape(str(ROOT))}</code></span>
          <span>Atualizado em {html.escape(now_iso())}</span>
          <span>Perfis ativos: {metrics.get("profiles_total", 0)}</span>
        </div>
      </div>
      <div class="stat-ribbon">
        <div class="stat"><b>{metrics.get("sources_total", 0)}</b><span>fontes na malha de ingestao</span></div>
        <div class="stat"><b>{metrics.get("merged_entries", 0)}</b><span>entradas unicas no master</span></div>
        <div class="stat"><b>{metrics.get("validated_entries", 0)}</b><span>links aprovados no funcional</span></div>
        <div class="stat"><b>{round((validation.get("valid", 0) / max(1, validation.get("total_checked", 1))) * 100, 2)}%</b><span>taxa de sucesso da ultima validacao</span></div>
      </div>
    </div>
  </section>

  <section class="main-grid">
    <aside class="panel stack">
      <div>
        <h2>Filtro e recorte</h2>
        <p class="muted">Use os perfis para recortes prontos ou refine a biblioteca por texto, grupo e fonte.</p>
      </div>

      <div class="controls">
        <input id="search" type="search" placeholder="Buscar por canal, grupo, host ou fonte">
        <select id="groupFilter"><option value="">Todos os grupos</option></select>
        <select id="sourceFilter"><option value="">Todas as fontes</option></select>
      </div>

      <div>
        <h3>Perfis</h3>
        <div id="profileStrip" class="profile-strip"></div>
      </div>

      <div class="panel" style="padding:16px;">
        <h3>Pack atual</h3>
        <div id="profileManifest" class="list" style="max-height:260px;"></div>
      </div>
    </aside>

    <section class="stack">
      <div class="panel player-shell">
        <div>
          <h2 id="playerTitle">Selecione um item da biblioteca</h2>
          <div id="playerMeta" class="micro"></div>
        </div>
        <div class="video-wrap">
          <video id="player" controls playsinline preload="none"></video>
          <div id="videoEmpty" class="video-empty">Escolha um stream e use mpv como player principal. O teste no navegador existe apenas para comparar suporte nativo e pode falhar por CORS.</div>
        </div>
        <div class="action-row">
          <button id="mpvBtn" class="primary" type="button" disabled>Play in mpv</button>
          <button id="playBtn" type="button">Try browser player</button>
          <button id="stopMpvBtn" type="button" disabled>Stop mpv</button>
          <a id="openBtn" href="#" target="_blank" rel="noreferrer">Open raw URL</a>
          <button id="copyBtn" type="button">Copy URL</button>
        </div>
        <div id="playerStatus" class="footer-note">Use mpv para playback confiavel. O player do navegador e apenas um fallback e muitos HLS publicos bloqueiam CORS.</div>
      </div>

      <div class="panel">
        <div class="library-head">
          <div>
            <h2>Biblioteca viva</h2>
            <div id="libraryCount" class="muted"></div>
          </div>
          <div class="muted">Base ativa: <code>{html.escape(str(library_path))}</code></div>
        </div>
        <div id="entryList" class="list"></div>
      </div>
    </section>
  </section>

  <section class="insight-grid">
    <div class="panel">
      <h2>Ranking de fontes</h2>
      <table>
        <thead><tr><th>Fonte</th><th>Validas</th><th>Invalidas</th><th>Score</th></tr></thead>
        <tbody id="rankingTable"></tbody>
      </table>
    </div>
    <div class="panel">
      <h2>Ultimos downloads</h2>
      <table>
        <thead><tr><th>Grupo</th><th>Fonte</th><th>Status</th><th>Linhas</th></tr></thead>
        <tbody id="fetchTable"></tbody>
      </table>
    </div>
  </section>
</div>

<script src="https://cdn.jsdelivr.net/npm/hls.js@latest"></script>
<script id="payload" type="application/json">{payload_b64}</script>
<script>
const data = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(document.getElementById("payload").textContent.trim()), (char) => char.charCodeAt(0))));
const searchEl = document.getElementById("search");
const groupFilterEl = document.getElementById("groupFilter");
const sourceFilterEl = document.getElementById("sourceFilter");
const listEl = document.getElementById("entryList");
const countEl = document.getElementById("libraryCount");
const profileStripEl = document.getElementById("profileStrip");
const profileManifestEl = document.getElementById("profileManifest");
const rankingTableEl = document.getElementById("rankingTable");
const fetchTableEl = document.getElementById("fetchTable");
const playerEl = document.getElementById("player");
const playerTitleEl = document.getElementById("playerTitle");
const playerMetaEl = document.getElementById("playerMeta");
const playerStatusEl = document.getElementById("playerStatus");
const videoEmptyEl = document.getElementById("videoEmpty");
const openBtn = document.getElementById("openBtn");
const copyBtn = document.getElementById("copyBtn");
const playBtn = document.getElementById("playBtn");
const mpvBtn = document.getElementById("mpvBtn");
const stopMpvBtn = document.getElementById("stopMpvBtn");

let activeProfile = "";
let selectedEntry = null;
let activeHls = null;
let backendAvailable = false;
let mpvFallbackInFlight = false;
let hlsProxyAvailable = false;

const groups = [...new Set(data.entries.map((entry) => entry.group).filter(Boolean))].sort();
const sources = [...new Set(data.entries.map((entry) => entry.source).filter(Boolean))].sort();
for (const group of groups) {{
  const option = document.createElement("option");
  option.value = group;
  option.textContent = group;
  groupFilterEl.appendChild(option);
}}
for (const source of sources) {{
  const option = document.createElement("option");
  option.value = source;
  option.textContent = source;
  sourceFilterEl.appendChild(option);
}}

function renderProfiles() {{
  const allChip = document.createElement("button");
  allChip.type = "button";
  allChip.className = "profile-chip" + (!activeProfile ? " active" : "");
  allChip.textContent = "Tudo";
  allChip.onclick = () => {{
    activeProfile = "";
    renderProfiles();
    renderEntries();
  }};
  profileStripEl.replaceChildren(allChip);

  data.profiles.forEach((profile) => {{
    const button = document.createElement("button");
    button.type = "button";
    button.className = "profile-chip" + (activeProfile === profile.slug ? " active" : "");
    button.textContent = profile.title;
    button.title = profile.description || profile.title;
    button.onclick = () => {{
      activeProfile = activeProfile === profile.slug ? "" : profile.slug;
      renderProfiles();
      renderEntries();
    }};
    profileStripEl.appendChild(button);
  }});
}}

function renderProfileManifest() {{
  profileManifestEl.replaceChildren();
  if (!data.profiles.length) {{
    const empty = document.createElement("div");
    empty.className = "muted";
    empty.textContent = "Nenhum perfil gerado ainda.";
    profileManifestEl.appendChild(empty);
    return;
  }}
  data.profiles.forEach((profile) => {{
    const card = document.createElement("div");
    card.className = "entry";
    card.innerHTML = `
      <strong>${{profile.title}}</strong>
      <div class="muted">${{profile.description || "Playlist personalizada"}}</div>
      <div class="micro">
        <span class="badge">${{profile.entries}} itens</span>
        <a class="badge" href="../../playlists/current/profiles/${{profile.slug}}.m3u">abrir .m3u</a>
      </div>
    `;
    profileManifestEl.appendChild(card);
  }});
}}

function activeProfileConfig() {{
  return data.profiles.find((profile) => profile.slug === activeProfile) || null;
}}

function entryMatchesProfile(entry, profile) {{
  if (!profile) return true;
  const hay = [entry.display, entry.title, entry.group, entry.source, entry.host, entry.url].join(" ").toLowerCase();
  if (profile.sources?.length && !profile.sources.includes(entry.source)) return false;
  if (profile.groups?.length && !profile.groups.includes(entry.group)) return false;
  if (profile.hosts?.length && !profile.hosts.includes(entry.host)) return false;
  if (profile.include?.length && !profile.include.some((token) => hay.includes(String(token).toLowerCase()))) return false;
  if (profile.exclude?.length && profile.exclude.some((token) => hay.includes(String(token).toLowerCase()))) return false;
  return true;
}}

function filteredEntries() {{
  const query = searchEl.value.trim().toLowerCase();
  const group = groupFilterEl.value;
  const source = sourceFilterEl.value;
  const profile = activeProfileConfig();
  return data.entries.filter((entry) => {{
    if (query) {{
      const hay = [entry.display, entry.title, entry.group, entry.source, entry.host, entry.url].join(" ").toLowerCase();
      if (!hay.includes(query)) return false;
    }}
    if (group && entry.group !== group) return false;
    if (source && entry.source !== source) return false;
    return entryMatchesProfile(entry, profile);
  }});
}}

function renderEntries() {{
  const entries = filteredEntries();
  countEl.textContent = `${{entries.length}} entradas visiveis de ${{data.entries.length}} na biblioteca ativa`;
  listEl.replaceChildren();
  if (!entries.length) {{
    const empty = document.createElement("div");
    empty.className = "muted";
    empty.textContent = "Nenhum resultado para o recorte atual.";
    listEl.appendChild(empty);
    return;
  }}
  entries.slice(0, 400).forEach((entry) => {{
    const row = document.createElement("article");
    row.className = "entry" + (selectedEntry?.url === entry.url ? " active" : "");
    row.innerHTML = `
      <strong>${{entry.display}}</strong>
      <div class="micro">
        <span class="badge">${{entry.group || "sem grupo"}}</span>
        <span class="badge">${{entry.source}}</span>
        <span class="badge">${{entry.host}}</span>
      </div>
    `;
    row.onclick = () => {{
      selectedEntry = entry;
      hydratePlayer(entry);
      renderEntries();
    }};
    listEl.appendChild(row);
  }});
}}

function hydratePlayer(entry) {{
  mpvFallbackInFlight = false;
  playerTitleEl.textContent = entry.display;
  playerMetaEl.innerHTML = `
    <span class="badge">${{entry.group || "sem grupo"}}</span>
    <span class="badge">${{entry.source}}</span>
    <span class="badge">${{entry.host}}</span>
  `;
  openBtn.href = entry.url;
  videoEmptyEl.style.display = "none";
  playerStatusEl.textContent = `URL ativa: ${{entry.url}}`;
}}

function stopPlayback() {{
  if (activeHls) {{
    activeHls.destroy();
    activeHls = null;
  }}
  playerEl.pause();
  playerEl.removeAttribute("src");
  playerEl.load();
}}

async function callBackend(path, payload = {{}}, method = "POST") {{
  const response = await fetch(path, {{
    method,
    headers: {{ "Content-Type": "application/json" }},
    body: method === "GET" ? undefined : JSON.stringify(payload),
  }});
  const data = await response.json();
  if (!response.ok || !data.ok) {{
    throw new Error(data.error || `backend ${{method}} ${{path}} falhou`);
  }}
  return data;
}}

function localHlsUrl(url) {{
  return hlsProxyAvailable ? `/hls-proxy?url=${{encodeURIComponent(url)}}` : url;
}}

function playSelected() {{
  if (!selectedEntry) return;
  mpvFallbackInFlight = false;
  stopPlayback();
  const url = selectedEntry.url;
  const looksHls = /\\.m3u8($|\\?)/i.test(url);
  if (window.Hls && Hls.isSupported() && looksHls) {{
    activeHls = new Hls({{ enableWorker: true, lowLatencyMode: true }});
    activeHls.loadSource(localHlsUrl(url));
    activeHls.attachMedia(playerEl);
    activeHls.on(Hls.Events.MANIFEST_PARSED, () => playerEl.play().catch(() => null));
    activeHls.on(Hls.Events.ERROR, (_, data) => {{
      const reason = data.details || data.type || "erro desconhecido";
      if (backendAvailable && !mpvFallbackInFlight) {{
        mpvFallbackInFlight = true;
        playerStatusEl.textContent = `Browser bloqueou ou falhou no HLS (${{reason}}). Alternando para mpv.`;
        playInMpv(`fallback automatico apos falha HLS: ${{reason}}`);
        return;
      }}
      playerStatusEl.textContent = `Browser bloqueou ou falhou no HLS (${{reason}}). Use Play in mpv para contornar CORS.`;
    }});
    playerStatusEl.textContent = hlsProxyAvailable
      ? "Tentando playback via HLS.js com relay local para evitar CORS."
      : "Tentando playback via HLS.js direto; se aparecer CORS no console, use Play in mpv.";
    return;
  }}
  playerEl.src = url;
  playerEl.play().then(() => {{
    playerStatusEl.textContent = "Playback via suporte nativo do navegador.";
  }}).catch(() => {{
    if (backendAvailable && !mpvFallbackInFlight) {{
      mpvFallbackInFlight = true;
      playInMpv("fallback automatico apos recusa do navegador");
      return;
    }}
    playerStatusEl.textContent = "O navegador recusou o stream. Use Play in mpv para playback nativo.";
  }});
}}

async function playInMpv(reason = "") {{
  if (!selectedEntry) return;
  if (!backendAvailable) {{
    playerStatusEl.textContent = "Backend local indisponivel. Abra com ./iptv-manager.sh serve para habilitar mpv.";
    return;
  }}
  stopPlayback();
  try {{
    const data = await callBackend("/api/play", {{ url: selectedEntry.url, title: selectedEntry.display }});
    playerStatusEl.textContent = `${{reason ? reason + ". " : ""}}mpv ativo: ${{data.mpv.title || selectedEntry.display}}`;
  }} catch (error) {{
    playerStatusEl.textContent = `Falha ao tocar no mpv: ${{error.message}}`;
  }}
}}

async function stopMpv() {{
  if (!backendAvailable) return;
  try {{
    await callBackend("/api/stop", {{}});
    playerStatusEl.textContent = "mpv parado.";
  }} catch (error) {{
    playerStatusEl.textContent = `Falha ao parar mpv: ${{error.message}}`;
  }}
}}

async function detectBackend() {{
  try {{
    const data = await callBackend("/api/state", {{}}, "GET");
    backendAvailable = true;
    hlsProxyAvailable = Boolean(data.hls_proxy);
    mpvBtn.disabled = false;
    stopMpvBtn.disabled = false;
    if (data.mpv?.running && !data.mpv?.idle) {{
      playerStatusEl.textContent = `Control room online. mpv atual: ${{data.mpv.title || data.mpv.path || "ativo"}}`;
    }} else {{
      playerStatusEl.textContent = hlsProxyAvailable
        ? "Control room online. Browser HLS usa relay local; mpv continua sendo o playback mais confiavel."
        : "Control room online. Use Play in mpv para evitar bloqueios CORS do navegador.";
    }}
  }} catch {{
    backendAvailable = false;
    hlsProxyAvailable = false;
    mpvBtn.disabled = true;
    stopMpvBtn.disabled = true;
    playerStatusEl.textContent = "Control room backend indisponivel. Inicie com ./iptv-manager.sh serve; sem isso, so o fallback do navegador fica ativo.";
  }}
}}

copyBtn.onclick = async () => {{
  if (!selectedEntry) return;
  try {{
    await navigator.clipboard.writeText(selectedEntry.url);
    playerStatusEl.textContent = "URL copiada para a area de transferencia.";
  }} catch {{
    playerStatusEl.textContent = "Nao foi possivel copiar automaticamente.";
  }}
}};
playBtn.onclick = () => playSelected();
mpvBtn.onclick = () => playInMpv();
stopMpvBtn.onclick = () => stopMpv();
searchEl.oninput = () => renderEntries();
groupFilterEl.onchange = () => renderEntries();
sourceFilterEl.onchange = () => renderEntries();

data.ranking.forEach((row) => {{
  const tr = document.createElement("tr");
  tr.innerHTML = `<td>${{row.source}}</td><td>${{row.valid}}</td><td>${{row.invalid}}</td><td>${{row.score}}</td>`;
  rankingTableEl.appendChild(tr);
}});
if (!data.ranking.length) {{
  const tr = document.createElement("tr");
  tr.innerHTML = '<td colspan="4" class="muted">Sem dados de validacao ainda.</td>';
  rankingTableEl.appendChild(tr);
}}

data.fetch.forEach((row) => {{
  const tr = document.createElement("tr");
  tr.innerHTML = `<td>${{row.group || ""}}</td><td>${{row.name || ""}}</td><td>${{row.status || ""}}</td><td>${{row.lines || 0}}</td>`;
  fetchTableEl.appendChild(tr);
}});
if (!data.fetch.length) {{
  const tr = document.createElement("tr");
  tr.innerHTML = '<td colspan="4" class="muted">Sem downloads registrados.</td>';
  fetchTableEl.appendChild(tr);
}}

renderProfiles();
renderProfileManifest();
renderEntries();
detectBackend();
if (data.entries.length) {{
  selectedEntry = data.entries[0];
  hydratePlayer(selectedEntry);
  renderEntries();
}}
</script>
</body>
</html>
"""
    path.write_text(html_text, encoding="utf-8")
    (DASHBOARD_DIR / "latest.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def archive_outputs(today: str | None = None) -> dict:
    today = today or today_str()
    dest = ARCHIVE_DIR / today
    dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in ["master.m3u", "normalized.m3u", "functional.m3u"]:
        src = CURRENT_DIR / name
        if src.exists():
            shutil.copy2(src, dest / name)
            copied.append(name)
    if PROFILE_CURRENT_DIR.exists():
        target_profiles = dest / "profiles"
        if target_profiles.exists():
            shutil.rmtree(target_profiles)
        shutil.copytree(PROFILE_CURRENT_DIR, target_profiles)
        copied.append("profiles/")
    return {"archived_to": str(dest), "files": copied}


def daily_refresh() -> dict:
    report = {
        "discover": discover_sources(),
        "fetch": fetch_sources(),
        "merge": merge_playlists(),
        "normalize": normalize_playlist(),
        "validate": validate_playlist(),
        "profiles": build_profiles(),
    }
    stats = build_stats()
    report["stats"] = stats
    report["dashboard"] = str(render_dashboard(stats))
    report["archive"] = archive_outputs()
    (REPORTS_DIR / today_str()).mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / today_str() / "daily.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def parse_cli_playlist(input_file: Path) -> None:
    entries = parse_playlist_file(
        input_file,
        SourceSpec(
            input_file.stem, str(input_file), input_file.parent.name, "", "parse"
        ),
    )
    writer = csv.writer(sys.stdout, delimiter="\t")
    writer.writerow(["group", "source", "title", "url"])
    for e in entries:
        writer.writerow([e.source_group, e.source, e.title, e.url])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="IPTV workspace pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("discover", help="descobre novas fontes M3U a partir dos seeds")
    p.add_argument("--max-links", type=int, default=500)
    p.set_defaults(func=lambda args: discover_sources(args.max_links))

    p = sub.add_parser("fetch", help="baixa fontes diretas e descobertas")
    p.add_argument("--timeout", type=int, default=DEFAULT_FETCH_TIMEOUT)
    p.add_argument("--workers", type=int, default=DEFAULT_FETCH_WORKERS)
    p.add_argument("--progress-every", type=int, default=25)
    p.add_argument("--limit", type=int, default=DEFAULT_FETCH_LIMIT)
    p.set_defaults(
        func=lambda args: fetch_sources(
            args.timeout, args.workers, args.progress_every, args.limit
        )
    )

    p = sub.add_parser("merge", help="une as listas brutas em um master")
    p.add_argument("--input-dir", default="")
    p.set_defaults(
        func=lambda args: (
            merge_playlists(Path(args.input_dir).expanduser())
            if args.input_dir
            else merge_playlists()
        )
    )

    p = sub.add_parser("normalize", help="filtra, deduplica e enriquece o master")
    p.add_argument("--input", default="")
    p.set_defaults(
        func=lambda args: (
            normalize_playlist(Path(args.input).expanduser())
            if args.input
            else normalize_playlist()
        )
    )

    p = sub.add_parser("validate", help="valida streams e gera a playlist funcional")
    p.add_argument("--input", default="")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--limit", type=int, default=DEFAULT_VALIDATION_LIMIT)
    p.add_argument("--progress-every", type=int, default=50)
    p.set_defaults(
        func=lambda args: validate_playlist(
            Path(args.input).expanduser() if args.input else None,
            args.timeout,
            args.workers,
            args.limit,
            args.progress_every,
        )
    )

    p = sub.add_parser("stats", help="mostra estatísticas em JSON")
    p.set_defaults(func=lambda args: build_stats())

    p = sub.add_parser("dashboard", help="gera o dashboard HTML local")
    p.set_defaults(func=lambda args: render_dashboard(build_stats()))

    p = sub.add_parser("daily", help="executa o fluxo completo diário")
    p.set_defaults(func=lambda args: daily_refresh())

    p = sub.add_parser(
        "profiles", help="gera playlists personalizadas a partir do catalogo atual"
    )
    p.set_defaults(func=lambda args: build_profiles())

    p = sub.add_parser("archive", help="arquiva a saída atual")
    p.set_defaults(func=lambda args: archive_outputs())

    p = sub.add_parser("search", help="busca entradas nas playlists atuais")
    p.add_argument("--query", required=True)
    p.add_argument("--input", default="")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(
        func=lambda args: search_entries(
            args.query,
            Path(args.input).expanduser() if args.input else None,
            args.limit,
        )
    )

    p = sub.add_parser("parse", help="imprime TSV da playlist para uso com fzf")
    p.add_argument("--input", default=str(CURRENT_DIR / "normalized.m3u"))
    p.set_defaults(func=lambda args: parse_cli_playlist(Path(args.input).expanduser()))

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    result = args.func(args)
    if isinstance(result, Path):
        print(result)
        return 0
    if isinstance(result, dict):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if isinstance(result, list):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
