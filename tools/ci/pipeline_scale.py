"""Servidor e medição dentro do namespace de rede isolado do ensaio COV-13."""

import argparse
import json
import resource
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = "http://127.0.0.1:18283"
WORK = Path("/fixture")
CGROUP = Path("/sys/fs/cgroup")
STAGES = {
    "fetch": ["fetch", "--workers", "4", "--timeout", "30"],
    "merge": ["merge"],
    "linear": ["normalize"],
    "vod": ["normalize", "--vod-only"],
    "validate": ["validate", "--workers", "2", "--timeout", "5", "--limit", "2"],
}


def generate(root: Path, live: int, vod: int) -> None:
    for kind, size, group, ext in [
        ("live", live, "BR | Noticias", "ts"),
        ("vod", vod, "Filmes", "mp4"),
    ]:
        with (root / f"{kind}.m3u").open("w", encoding="utf-8") as out:
            out.write("#EXTM3U\n")
            for i in range(size):
                out.write(
                    f'#EXTINF:-1 tvg-id="{kind}{i}.br" group-title="{group}",BR | Sintetico {kind} {i:08d}\n{BASE}/{kind}/{i}.{ext}\n'
                )
    with (root / "guide.xml").open("w", encoding="utf-8") as out:
        out.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv>\n')
        for i in range(live):
            out.write(
                f'<channel id="live{i}.br"><display-name>Canal {i}</display-name></channel>\n'
            )
        for i in range(live):
            out.write(
                f'<programme channel="live{i}.br" start="20260101000000 +0000" stop="20260101010000 +0000"><title>Teste {i}</title></programme>\n'
            )
        out.write("</tv>\n")


@contextmanager
def serve(root: Path, latency_ms: int, error: int, truncate: int, port=18283):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(latency_ms / 1000)
            if self.path == "/error.m3u":
                self.send_error(error)
                return
            short = self.path == "/short.m3u"
            if self.path.startswith("/live/"):
                path = root / "clip.ts"
            elif self.path in {"/guide.xml", "/live.m3u", "/vod.m3u"} or short:
                path = root / ("live.m3u" if short else self.path[1:])
            else:
                self.send_error(404)
                return
            size = path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Type",
                "video/mp2t" if path.suffix == ".ts" else "application/octet-stream",
            )
            self.end_headers()
            with path.open("rb") as src:
                if short:
                    self.wfile.write(src.read(min(truncate, size - 1)))
                else:
                    try:
                        shutil.copyfileobj(src, self.wfile)
                    except (ConnectionResetError, BrokenPipeError):
                        pass  # O preflight lê só o prefixo do vídeo.

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def check_peak(peak: int, limit: int, oom: int) -> None:
    if not 0 < peak <= limit or oom:
        raise RuntimeError(f"pico={peak}, limite={limit}, OOM={oom}")


def expect(label, actual, expected):
    if actual != expected:
        raise RuntimeError(f"{label}: esperado {expected}, obtido {actual}")


def check_limits(memory_mib: int) -> None:
    for name, expected in (
        ("memory.max", memory_mib * 1024**2),
        ("memory.swap.max", 0),
    ):
        expect(name, (CGROUP / name).read_text().strip(), str(expected))


def verify(args):
    (reports,) = Path("data/reports").glob("*/run-scale.json")
    manifest = json.loads(reports.read_text())
    stage = {"linear": "normalize", "vod": "normalize_vod"}.get(args.stage, args.stage)
    expect("run", manifest["status"], "completed")
    expect(stage, stage in manifest["stages"], True)
    if stage == "fetch":
        rows = json.loads((reports.parent / "fetch.json").read_text())
        sources = {r["name"]: r["status"] for r in rows}
        expect("fontes", sources, dict(live="ok", vod="ok", error="fail", short="fail"))
        expect(
            "5xx",
            next(r for r in rows if r["name"] == "error")["http_status"],
            args.error,
        )
        with closing(sqlite3.connect("file:data/catalog.db?mode=ro", uri=True)) as db:
            counts = dict(
                db.execute(
                    "SELECT status, count(*) FROM source_fetches GROUP BY status"
                )
            )
        expect("catálogo", counts, {"ok": 2, "fail": 2})
        return {"sources": {r["name"]: [r["status"], r["detail"]] for r in rows}}
    checked = min(2, args.live)
    outputs = {
        "merge": {"master": args.live, "vod-merged": args.vod},
        "normalize": {"normalized": args.live},
        "normalize_vod": {"vod-normalized": args.vod},
        "validate": {"functional": checked},
    }[stage]
    for name, expected in outputs.items():
        with Path(f"playlists/current/{name}.m3u").open("rb") as playlist:
            count = sum(line.startswith(b"#EXTINF:") for line in playlist)
        expect(name, count, expected)
    # As duas normalizações emitem o mesmo nome de fase, no mesmo run.
    if stage in {"merge", "normalize", "normalize_vod"}:
        progress = json.loads(Path("data/run-progress/scale.json").read_text())
        phase = "merge" if stage == "merge" else "normalize"
        completed = sum(
            event["stage"] == phase and event["status"] == "completed"
            for event in progress["phase_timings"]
        )
        expect(phase, completed, 2 if stage == "normalize_vod" else 1)
    if stage == "validate":
        validation = json.loads((reports.parent / "validation.json").read_text())
        for field in ["total_checked", "valid", "published"]:
            expect(field, validation[field], checked)
    return {"playlists": outputs}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["prepare", *STAGES])
    parser.add_argument("--live", type=int, default=100)
    parser.add_argument("--vod", type=int, default=200000)
    parser.add_argument("--latency-ms", type=int, default=10)
    parser.add_argument("--error", type=int, default=503)
    parser.add_argument("--truncate", type=int, default=16)
    parser.add_argument("--memory-mib", type=int)
    args = parser.parse_args()
    if args.memory_mib is not None:
        check_limits(args.memory_mib)
        expect("entrypoint", Path("/proc/1/comm").read_text().strip(), "tini")
    if (
        min(args.live, args.vod, args.truncate) < 1
        or args.latency_ms < 0
        or not 500 <= args.error < 600
    ):
        parser.error("tamanho, latência ou código HTTP inválido")
    if args.stage == "prepare":
        with (WORK / "report.jsonl").open("a") as out:
            print(json.dumps(vars(args)), file=out)
        generate(WORK, args.live, args.vod)
        Path("config/sources.txt").write_text(
            "".join(
                f"{kind}|{BASE}/{kind}.m3u|scale\n"
                for kind in ["live", "vod", "error", "short"]
            )
        )
        Path("config/epgs.txt").write_text(f"guide|{BASE}/guide.xml\n")
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=25",
                "-t",
                "6",
                "-threads",
                "1",
                "-c:v",
                "mpeg2video",
                str(WORK / "clip.ts"),
            ],
            check=True,
        )
        return
    with serve(WORK, args.latency_ms, args.error, args.truncate):
        start = time.monotonic()
        result = subprocess.run([sys.executable, "streamworks", *STAGES[args.stage]])
        elapsed = round(time.monotonic() - start, 3)
        peak = int((CGROUP / "memory.peak").read_text())
        limit = int((CGROUP / "memory.max").read_text())
        events = dict(
            line.split() for line in (CGROUP / "memory.events").read_text().splitlines()
        )
        row = dict(
            stage=args.stage,
            seconds=elapsed,
            peak_bytes=peak,
            process_peak_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
            limit_bytes=limit,
            events=events,
            exit_code=result.returncode,
        )
        row["ok"] = False
        try:
            check_peak(peak, limit, int(events["oom"]))
            result.check_returncode()
            row.update(verify(args))
            row["ok"] = True
        finally:
            print(json.dumps(row))
            with (WORK / "report.jsonl").open("a") as out:
                print(json.dumps(row), file=out)


if __name__ == "__main__":
    main()
