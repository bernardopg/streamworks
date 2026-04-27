# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**IPTV Workspace** — a local workspace for discovering, downloading, consolidating, normalizing, validating, and publishing M3U playlists with a predictable operation flow. The main pipeline is driven by Python and has both CLI and desktop GUI interfaces.

Core flow:
1. Discover new playlists from controlled seeds
2. Fetch declared sources
3. Consolidate into a master library
4. Normalize and filter invalid entries
5. Validate streams via ffmpeg/curl with SQLite cache (TTL 24h) and per-host rate limiting
6. Generate thematic profiles
7. Publish local dashboard and archive daily results

## Common Commands

### Daily Operation

```bash
cd /home/bitter/iptv

# Quick library update (fetch → merge → normalize → profiles → dashboard)
./iptv update

# Validate current library (tests stream URLs, outputs functional.m3u)
./iptv validate

# Full validation with dedicated log and lock
./iptv full-validation

# Complete daily cycle (discover → fetch → merge → normalize → validate → profiles → dashboard → archive)
./iptv daily

# Open dashboard in browser
./iptv dashboard --open

# Open desktop GUI
./iptv-gui
```

### Low-level Pipeline Steps

Each step can be run independently via `src/iptv_pipeline.py`:

```bash
python3 src/iptv_pipeline.py discover      # crawl discovery seeds
python3 src/iptv_pipeline.py fetch         # download sources
python3 src/iptv_pipeline.py merge         # consolidate playlists
python3 src/iptv_pipeline.py normalize     # filter/clean
python3 src/iptv_pipeline.py validate      # test streams (can be slow)
python3 src/iptv_pipeline.py profiles      # generate thematic profiles
python3 src/iptv_pipeline.py dashboard     # render web UI
python3 src/iptv_pipeline.py archive       # snapshot daily output
```

### Useful Parameters

Many commands accept:
- `--workers N` — concurrency level (default: 32 for fetch, 32 for validation)
- `--timeout N` — HTTP timeout in seconds (default: 20 for validation, 45 for fetch)
- `--limit N` — process only N items (0 = no limit, default: 0)
- `--progress-every N` — log progress every N items
- `--input <path>` — input playlist file (for validate, normalize, etc.)
- `--no-cache` — (validate only) skip and discard the SQLite validation cache

### Cache and rate limiting commands

```bash
./iptv cache-stats          # show cache hit counts from data/validation_cache.db
./iptv cache-purge          # remove expired entries from the cache
./iptv validate --no-cache  # force re-test of all streams
```

Example:
```bash
./iptv validate --workers 12 --timeout 10 --limit 500
./iptv update --workers 24 --timeout 60 --progress-every 50
```

### Environment Variables

| Variable | Default | Scope |
|----------|---------|-------|
| `IPTV_USER_AGENT` | Chrome 124 UA | fetch + validate |
| `IPTV_TIMEOUT` | `20` | validation timeout (seconds) |
| `IPTV_WORKERS` | `32` | validation thread count |
| `IPTV_FETCH_TIMEOUT` | `45` | fetch timeout (seconds) |
| `IPTV_FETCH_WORKERS` | `32` | fetch thread count |
| `IPTV_FETCH_RETRIES` | `1` | fetch retry count |
| `VALIDATION_LIMIT` | `0` | items to validate (0 = all) |
| `IPTV_CACHE_TTL` | `86400` | validation cache TTL in seconds (0 = disabled) |
| `IPTV_HOST_CONCURRENCY` | `4` | max simultaneous connections per hostname |
| `IPTV_HOST_DELAY_MS` | `0` | min delay between requests to same host (ms) |
| `IPTV_BEARER_<HOST>` | — | Bearer token for a specific host (HOST in UPPER_SNAKE) |
| `IPTV_DISCOVER_WORKERS` | `8` | parallel threads for seed crawling |
| `IPTV_DISCOVER_CACHE_TTL` | `86400` | cache TTL for crawled seed pages (0 = disabled) |
| `IPTV_DEBUG` | — | set to `1` to print full tracebacks on error |
| `IPTV_ALERT_DROP_PCT` | `30` | success-rate drop (pp) that triggers mass-failure alert |
| `IPTV_ALERT_MIN_ENTRIES` | `50` | minimum entries before alert is evaluated |

## Architecture

### Component Layout

```
iptv_pipeline.py  — Pure pipeline: discover, fetch, merge, normalize, validate, profiles, dashboard, archive
    ↑
iptv_ops.py       — CLI wrapper: parses ./iptv commands, calls pipeline, handles Kodi/player integration
    ↑
./iptv            — Entry point (Python wrapper script)

iptv_gui.py       — Tk desktop GUI (dark theme, threaded commands, log pane)
    ↓
control_room_server.py  — HTTP server for web dashboard (local port 8472)

webui/            — HTML/CSS/JS templates for dashboard (index.html, styles.css, app.js)
```

### Data Flow

**Inputs:**
- `config/sources.txt` — direct URLs to fetch
- `config/discovery_seeds.txt` — seeds for crawling (iptv-org repo, GitHub searches, etc.)
- `config/source_allowlist.txt` — domain whitelist for crawler
- `config/filters.txt` — regex patterns to reject noise/placeholders
- `config/profiles.json` — thematic profile definitions
- `config/epgs.txt` — EPG/XMLTV sources to inject in playlist headers
- `config/gui_settings.json` — GUI state (persisted by iptv_gui.py)

**Processing:**
1. `data/raw/<date>/` — raw downloads from fetch
2. `data/merged/<date>/` — consolidated master library
3. `data/normalized/<date>/` — filtered/cleaned library
4. `data/validated/<date>/` — streams that passed validation

**Outputs:**
- `playlists/current/master.m3u` — raw consolidated
- `playlists/current/normalized.m3u` — filtered
- `playlists/current/functional.m3u` — validated streams only
- `playlists/current/profiles/*.m3u` — thematic cuts
- `data/dashboard/index.html` — rendered web UI
- `data/dashboard/latest.json` — metrics consumed by GUI and web UI
- `data/reports/<date>/validation.json` — detailed validation results
- `data/reports/<date>/ranking.csv` — source ranking by working streams
- `playlists/archive/<date>/` — historical snapshots

### Key Classes and Functions

**iptv_pipeline.py:**
- `SourceSpec` — source declaration (name, URL, group, mode)
- `Entry` — playlist entry (source, URL, title, attributes)
- `fetch_sources(specs, ...)` — download playlists with retry/concurrency
- `merge_playlists(...)` — consolidate to master
- `normalize_playlist(...)` — apply filters
- `validate_playlist(...)` — test streams in parallel
- `build_profiles(...)` — generate thematic outputs
- `render_dashboard(...)` — generate HTML/JSON dashboard
- `daily_refresh(...)` — full pipeline in sequence

**iptv_ops.py:**
- `launch_player(url, player=mpv|vlc)` — play URL in external player
- `launch_kodi(...)` — configure IPTV Simple Client addon
- `automation_cron_line(schedule, command)` — format cron entries
- `automation_exec_start(command)` — systemd ExecStart format

**iptv_gui.py:**
- `Tk` GUI with dark theme (#0b0e14 base, #ff9557 accent amber)
- Actions: update, validate, serve, Kodi setup, play ad-hoc URL
- Worker thread for long-running commands with integrated log pane
- Hardware-aware performance presets: Econômico, Rápido, Balanceado, Agressivo, Laboratório, Overnight
- Automation tab for systemd/cron scheduling with real-time status

**control_room_server.py:**
- Flask/WSGI HTTP server on port 8472
- Exposes API endpoints for GUI and web dashboard
- Streaming output from running commands

### Validation Logic

The `validate_playlist()` function in iptv_pipeline.py:
- Reads M3U entries
- Tests each URL via HTTP HEAD request (fast) or GET (fallback)
- Filters out entries that timeout or fail
- Tracks per-source success rate for ranking
- Outputs functional.m3u and reports

Performance scales with `--workers` and `--timeout`:
- High workers + low timeout = aggressive (fast, may miss slow streams)
- Low workers + high timeout = conservative (slow, catches more)

## File Navigation

For quick onboarding:
1. **README.md** — user-facing overview and quick start
2. **docs/COMMANDS.md** — command reference with examples
3. **docs/CONFIGURATION.md** — config file descriptions
4. **src/iptv_ops.py** — CLI entry points and Kodi integration
5. **src/iptv_pipeline.py** — core pipeline, data structures, validation
6. **src/iptv_gui.py** — desktop GUI implementation
7. **src/control_room_server.py** — HTTP server for web UI
8. **src/webui/** — HTML/CSS/JS templates (use tokens like `__LATEST_JSON__`)

## Common Workflows

### Adding a New Source

1. Edit `config/sources.txt` with format: `name | url | group | notes | mode`
   - mode = `fetch` (download directly) or `crawl` (discover links within)
2. Run `./iptv update` to pull the new source
3. Check `playlists/current/master.m3u` for the entries

### Adjusting Validation Aggressiveness

- Edit `config/gui_settings.json` → `validation_preset` or use GUI presets
- Presets auto-scale `--workers` and `--timeout` based on hardware
- Run `./iptv validate --workers X --timeout Y` to override

### Scheduling Automation

Via GUI Automation tab:
- Select command (daily, update, validate, etc.)
- Enter cron schedule (e.g., `0 2 * * *` for 2 AM daily)
- Click install → systemd timer or cron entry created
- Logs go to `logs/cron.log`

Via command line:
```bash
python3 src/iptv_ops.py automation-install daily "0 2 * * *"
```

### Publishing for Kodi

1. Run `./iptv validate` to generate `playlists/current/functional.m3u`
2. In GUI or via `./iptv kodi-link`, configure addon path
3. Kodi's IPTV Simple Client reads the M3U + EPG from playlist headers

### Web Dashboard

- Static HTML generated at `data/dashboard/index.html`
- Consumes live metrics from `data/dashboard/latest.json` (updated by each command)
- Templates in `src/webui/` use Python string placeholders like `__LATEST_JSON__` or `__TIMESTAMP__`
- Theme: dark base (#0b0e14) with amber accent (#ff9557)
- Edit `src/webui/index.html`, `styles.css`, or `app.js` then run `./iptv dashboard` to regenerate

## Testing

No automated test suite in the repo. For manual testing:

```bash
# Test a single source
./iptv fetch --input config/sources.txt --limit 1

# Validate a subset to verify filters
./iptv validate --input playlists/current/normalized.m3u --limit 100

# Check filter behavior
python3 src/iptv_pipeline.py normalize --input data/merged/$(date +%Y-%m-%d)/master.m3u --dry-run
```

## Performance Notes

- **Fetch** scales with `--workers` and `--timeout`; network bandwidth and upstream server limits are the bottleneck
- **Validate** is I/O-bound; 32 workers handles most cases; increase timeout if your network is slow
- **Normalize** is regex-bound; single-threaded, usually instant for &lt;100k entries
- **Discover** crawls GitHub and iptv-org repo; can take several minutes depending on bandwidth and allowlist size
- Dashboard rendering (HTML + JSON) is negligible (~100ms for 10k entries)

## Design Patterns

1. **Config → Pipeline → Output** — Config files drive pipeline behavior; outputs are deterministic and reproducible
2. **Staged data** — Each pipeline stage outputs intermediate files so you can re-run downstream steps without re-fetching
3. **Concurrency via ThreadPoolExecutor** — fetch and validate use `concurrent.futures` with configurable worker count
4. **M3U as transport** — Playlists are the canonical data format; all tools consume and produce M3U
5. **Reports + Metrics** — JSON and CSV reports for analysis; `latest.json` is consumed by GUI/web dashboard for live updates
6. **CLI-first, GUI-optional** — Core logic in iptv_pipeline.py, CLI wrapper in iptv_ops.py, GUI is a thin layer over ops
7. **Deterministic daily snapshots** — Each `./iptv daily` or manual run creates timestamped outputs under `data/` and archives to `playlists/archive/`
