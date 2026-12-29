"""Um nome novo exige uma decisão explícita, mesmo dentro dos grupos existentes."""

import ast
from pathlib import Path

import runtime_settings as rs


def inventory(source):
    tree = ast.parse(source)
    constants = {
        n.targets[0].id: n.value.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and isinstance(n.value, ast.Constant)
    }
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and ast.unparse(node.target) == "INTEGRATIONS"
        ):
            for row in node.value.elts:
                for literal in row.elts[2].elts:
                    yield literal.value
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.comprehension)) and isinstance(
            node.iter, ast.Tuple
        ):
            for item in ast.walk(node.iter):
                if (
                    isinstance(item, ast.Constant)
                    and isinstance(item.value, str)
                    and (
                        item.value.lower().endswith("_proxy")
                        or item.value.startswith("IPTV_VOD_ENRICH_BUDGET_")
                    )
                ):
                    yield item.value
        if isinstance(node, ast.Compare) and any(
            ast.unparse(x) == "os.environ" for x in node.comparators
        ):
            key = node.left
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and ast.unparse(node.value) == "os.environ"
        ):
            key = node.slice
        elif isinstance(node, ast.Call) and node.args:
            name = ast.unparse(node.func)
            if (
                name in {"runtime_settings.get", "secret_store.get"}
                and len(node.args) >= 2
            ):
                key = node.args[1]
            elif name == "Check" and len(node.args) == 5:
                key = node.args[3]
            elif name in {
                "os.getenv",
                "os.environ.get",
                "env.get",
                "_int_env",
                "_env_float",
                "_env_flag",
                "_env_number",
                "_pct",
            } or ("os.environ" in name and name.endswith(".get")):
                key = node.args[0]
            else:
                continue
        else:
            continue
        value = (
            constants.get(key.id)
            if isinstance(key, ast.Name)
            else key.value
            if isinstance(key, ast.Constant)
            else None
        )
        if isinstance(value, str):
            yield value


def test_inventory_handles_helpers():
    assert list(
        inventory(
            'os.environ["A"]; os.getenv("B"); os.environ.get("C"); _env_flag("D", True)'
        )
    ) == list("ABCD")


def test_environment_catalog():
    keys = {
        key
        for path in (Path(__file__).parents[1] / "src").rglob("*.py")
        for key in inventory(path.read_text())
    }
    exceptions = {
        key
        for reason, group in GROUPS.items()
        if reason.strip()
        for key in group.split()
    }
    assert not exceptions.intersection(rs.BY_KEY)
    missing = keys - rs.BY_KEY.keys() - exceptions
    assert not missing, sorted(missing)
    for setting in rs.payload(Path("/nonexistent"), {})["settings"]:
        assert setting["help"] and setting["label"]
        assert setting["consumers"] and setting["apply"] in {
            "next_run",
            "immediate",
            "restart",
        }
        assert isinstance(setting["default"], str) and isinstance(
            setting["placeholder"], str
        )


GROUPS = {
    "Credenciais e endereços privados nunca entram no catálogo público.": """
        IPTV_CATALOG_READ_TOKENS IPTV_CONTROL_TOKEN
        IPTV_URL_FINGERPRINT_SALT OMDB_API_KEY PLAYLIST_TOKEN STREAMWORKS_EPG_URLS
        STREAMWORKS_TORRENT_URL TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID TMDB_API_TOKEN
        """,
    "Identidade, caminhos e serviços dependem da implantação ou do processo.": """
        IPTV_BOOT_ID IPTV_CATALOG_AUTH_MODE IPTV_EVENT_LOG IPTV_FULL_VALIDATION_LOCK_DIR
        IPTV_LOGO_PROXY_CACHE_DIR IPTV_MPV_SOCKET IPTV_RUN_TYPE IPTV_STREAM_VAULT_PATH
        IPTV_TRANSCODE_HLS_DIR IPTV_VALIDATION_CACHE_PATH IPTV_VOD_VALIDATION_CACHE_PATH
        STREAMWORKS_ACESTREAM_SESSIONS
        STREAMWORKS_ADDON_ALLOWED_HOSTS STREAMWORKS_BACKEND_MODE STREAMWORKS_EGRESS_ID
        STREAMWORKS_DEBRID_TEST_ORIGIN
        STREAMWORKS_FRESHNESS_ALERTS STREAMWORKS_FRESHNESS_GUIDE_HOURS
        STREAMWORKS_FRESHNESS_LIVE_HOURS STREAMWORKS_FRESHNESS_PUBLISH_HOURS
        STREAMWORKS_FRESHNESS_VOD_HOURS STREAMWORKS_HUB_URL STREAMWORKS_IMAGE_DIGEST
        STREAMWORKS_KODI_BUILD_ROOT STREAMWORKS_LATENCY_LIMITS
        STREAMWORKS_LIST_TMDB_DAILY_BUDGET STREAMWORKS_PIPELINE_LOCK
        STREAMWORKS_PIPELINE_TZ
        STREAMWORKS_PUBLIC_BASE_URL STREAMWORKS_REVISION STREAMWORKS_ROOT
        STREAMWORKS_RUN_ATTEMPT STREAMWORKS_RUN_ID STREAMWORKS_RUN_KIND
        STREAMWORKS_RUN_PRESET STREAMWORKS_RUN_SLOT STREAMWORKS_TAILNET_HOSTNAME
        STREAMWORKS_TORRENT_CACHE_MB STREAMWORKS_TORRENT_CONNECTIONS
        STREAMWORKS_TORRENT_DOWN_KBPS STREAMWORKS_TORRENT_UP_KBPS
        STREAMWORKS_SETTINGS_VERSION STREAMWORKS_VERBOSE_GPU_LOGS
        """,
    "Ambiente do sistema, rede e parâmetros do executor são externos ao pipeline.": """
        ALL_PROXY DISPLAY HTTPS_PROXY HTTP_PROXY JOURNAL_STREAM LOGNAME MALLOC_ARENA_MAX NO_PROXY USER
        VALIDATION_LIMIT WAYLAND_DISPLAY XDG_CONFIG_HOME XDG_DATA_HOME all_proxy
        http_proxy https_proxy no_proxy
        """,
    "Retenção e política de cache precisam ser coerentes com os bancos locais.": """
        IPTV_CACHE_TTL_TOKENIZED_VALID IPTV_CACHE_ADAPTIVE_CONFIRM_PCT IPTV_CACHE_ADAPTIVE_MIN_SAMPLES
        IPTV_CACHE_BACKOFF IPTV_CACHE_BATCHED IPTV_CACHE_DECAY_FLOOR_PCT
        IPTV_CACHE_DECAY_MIN_SAMPLES IPTV_CACHE_FLUSH_BATCH_SIZE IPTV_CACHE_HOST_TTL_MAX
        IPTV_CACHE_HOST_TTL_MIN IPTV_CACHE_INCREMENTAL_VACUUM_PAGES
        IPTV_CACHE_INVALID_RETENTION IPTV_CACHE_REUSE_INVALID IPTV_CACHE_TTL
        IPTV_CACHE_TTL_DEFINITIVE_INVALID IPTV_CACHE_TTL_HLS_VALID
        IPTV_CACHE_TTL_HTTP_VALID IPTV_CACHE_TTL_INVALID
        IPTV_CACHE_TTL_TRANSIENT_INVALID IPTV_CACHE_TTL_VALID IPTV_DISCOVER_CACHE_TTL
        IPTV_EVENT_RETENTION_DAYS IPTV_LINEAR_CARRY_DAYS IPTV_LOGO_CACHE_MAX_BYTES
        IPTV_LOGO_INDEX_TTL IPTV_LOGO_NEGATIVE_TTL IPTV_LOGO_PROXY_CACHE_TTL
        IPTV_LOGO_STABLE_TTL IPTV_LOGO_TRANSIENT_TTL IPTV_LOGO_TTL IPTV_STREAM_VAULT
        IPTV_STREAM_VAULT_DEFINITIVE_DAYS IPTV_STREAM_VAULT_DEFINITIVE_STREAK
        IPTV_STREAM_VAULT_IGNORE IPTV_STREAM_VAULT_MAX_DAYS
        IPTV_STREAM_VAULT_OK_MEMORY_DAYS IPTV_STREAM_VAULT_PLAYLIST
        IPTV_STREAM_VAULT_PROBATION_KNOWN_PCT IPTV_STREAM_VAULT_PROBATION_PCT
        IPTV_STREAM_VAULT_RECOVERY_FULL_PCT IPTV_STREAM_VAULT_SOFT_DAYS
        IPTV_STREAM_VAULT_SOFT_MAX_DAYS IPTV_STREAM_VAULT_SOFT_STREAK IPTV_TRANSCODE_TTL
        IPTV_TRANSCODE_VOD_TTL IPTV_VOD_CACHE_TTL_VALID IPTV_VOD_CARRY_DAYS
        """,
    "Proteções de publicação e alertas exigem revisão operacional.": """
        IPTV_ALERT_DROP_PCT IPTV_ALERT_MIN_ENTRIES IPTV_DAILY_NETWORK_GUARD
        IPTV_FULL_QUALITY_GATE IPTV_HEALTH_CONFIG_POOL_SHIFT_PCT
        IPTV_HEALTH_CONFIG_SOURCES_SHIFT_PCT IPTV_HEALTH_RATE_CRITICAL_PP
        IPTV_HEALTH_RATE_WARN_PP IPTV_HEALTH_SUCCESS_MIN_PCT
        IPTV_HOST_CIRCUIT_HEALTHY_FACTOR IPTV_HOST_CIRCUIT_HEALTHY_MIN_SEEN
        IPTV_HOST_CIRCUIT_HEALTHY_PCT IPTV_HOST_CIRCUIT_HEALTHY_PROBE_EVERY
        IPTV_NO_NOTIFY IPTV_PREFLIGHT000_QUARANTINE_MIN_PCT
        IPTV_PREFLIGHT000_QUARANTINE_MIN_URLS IPTV_PROTECT_SNAPSHOT
        IPTV_PUBLISH_ALLOW_DROP IPTV_PUBLISH_MAX_DEAD_PCT IPTV_PUBLISH_MAX_DROP_PCT
        IPTV_VOD_FORCE_PUBLISH IPTV_VOD_GATE_MIN_PREVIOUS IPTV_VOD_MAX_DROP_PCT
        """,
    "Regras de seleção e indexação afetam a composição do catálogo.": """
        IPTV_CANONICAL_GROUPS IPTV_CATALOG_MODE IPTV_CATALOG_PERSIST_VOD
        IPTV_CATALOG_STARTUP_CHECK IPTV_COUNTRY_SCOPE IPTV_COUNTRY_SCOPE_SOURCE_SHARE
        IPTV_DAILY_VOD IPTV_DEDUP_CANONICAL_ALLOWLIST IPTV_DEDUP_CANONICAL_DENYLIST
        IPTV_DEDUP_DRY_RUN IPTV_EPG_BACKOFF_FAILURES IPTV_EPG_BACKOFF_MAX_DAYS
        IPTV_EPG_MAX_BYTES IPTV_EPG_TIMEOUT IPTV_EPG_VALIDATION IPTV_EPG_WORKERS
        IPTV_FETCH_DEDUP_CONTENT IPTV_LOGO_ADOPT IPTV_LOGO_CANDIDATE_LIMIT
        IPTV_LOGO_CHANNEL_INDEX IPTV_LOGO_DEAD_HOST_MIN_URLS IPTV_LOGO_INDEX_TIMEOUT
        IPTV_LOGO_MAX_BYTES IPTV_LOGO_MAX_PER_HOST IPTV_LOGO_PROXY_MAX_BYTES
        IPTV_LOGO_RATE_LIMITED_HOSTS IPTV_LOGO_RATE_LIMIT_COOLDOWN
        IPTV_LOGO_RATE_LIMIT_HOST_BUDGET IPTV_LOGO_RATE_LIMIT_HOST_INTERVAL
        IPTV_LOGO_SIBLING_REUSE IPTV_LOGO_TIMEOUT IPTV_LOGO_UNMATCHED_REPORT_LIMIT
        IPTV_LOGO_USER_AGENT IPTV_MERGE_SPLIT_VOD IPTV_MOBILE_CATALOG_BUDGET_MIB
        IPTV_MOBILE_CATALOG_MAX_VARIANTS IPTV_TVG_TYPE_VOD IPTV_VOD_DOMAIN_SAMPLE
        IPTV_VOD_ENRICH_BUDGET_MOVIE IPTV_VOD_ENRICH_BUDGET_SERIES
        IPTV_VOD_HTTP_MAX_PER_HOST
        """,
    "Limites internos, paralelismo e heurísticas de validação exigem medição antes de mudar.": """
        IPTV_ACTIVE_ADAPTIVE_HOST_TIMEOUT_MAX IPTV_ACTIVE_ADAPTIVE_TIMEOUT
        IPTV_ACTIVE_DEFERRED_RETRY_MIN_GAP IPTV_ACTIVE_DEFERRED_RETRY_TIMEOUT
        IPTV_ACTIVE_DEFERRED_RETRY_WORKERS IPTV_ACTIVE_PROBE IPTV_ACTIVE_PROBE_TIMEOUT
        IPTV_ACTIVE_SLOW_HOST_MS IPTV_ACTIVE_SLOW_HOST_TIMEOUT IPTV_ACTIVE_THIRD_PASS
        IPTV_ACTIVE_THIRD_PASS_BUDGET IPTV_ACTIVE_THIRD_PASS_MIN_GAP
        IPTV_ADAPTIVE_PROBE_CONCURRENCY IPTV_ASYNC_HTTP
        IPTV_DAILY_REPORT_MAX_INLINE_BYTES IPTV_DAILY_REPORT_MAX_KEYS IPTV_DEBUG
        IPTV_DEFERRED_RETRY_HOST_BREAKER IPTV_DISCOVER_FETCH_BACKOFF
        IPTV_DISCOVER_FETCH_BACKOFF_MAX_RUNS IPTV_DISCOVER_FETCH_BACKOFF_MIN_FAILURES
        IPTV_DISCOVER_MAX_LINKS IPTV_DISCOVER_WORKERS IPTV_DNS_NAMESERVERS
        IPTV_EVENT_MAX_BYTES IPTV_FETCH_DEAD_MIN_DAYS IPTV_FETCH_EXHAUSTIVE_SOURCES
        IPTV_FETCH_LIMIT IPTV_FETCH_MAX_BYTES IPTV_FETCH_MIRROR_MAX_AGE_DAYS
        IPTV_FETCH_RETRIES IPTV_FETCH_TIMEOUT IPTV_FETCH_WORKERS
        IPTV_FFMPEG_ANALYZE_DURATION_US IPTV_FFMPEG_HEADROOM_WAIT_SECONDS
        IPTV_FFMPEG_MAX_ALLOC_BYTES IPTV_FFMPEG_PROBESIZE IPTV_FUNCTIONAL_GRACE_RUNS
        IPTV_HLS_PROXY_CHUNK_SIZE IPTV_HLS_PROXY_MANIFEST_LIMIT IPTV_HLS_PROXY_TIMEOUT
        IPTV_HOST_CIRCUIT_THRESHOLD IPTV_HOST_CONCURRENCY IPTV_HOST_DELAY_MS
        IPTV_HOST_PREFILTER IPTV_HOST_PREFILTER_LARGE_HOST_URLS
        IPTV_HOST_PREFILTER_MIN_SUCCESS_PCT IPTV_HOST_PREFILTER_MIN_URLS
        IPTV_HOST_PREFILTER_RESCUE_UPTIME_PCT IPTV_HOST_PREFILTER_SAMPLE
        IPTV_HOST_PREFILTER_SAMPLE_LARGE IPTV_HOST_PREFILTER_SAMPLE_WORKERS
        IPTV_HOST_PREFILTER_SEED IPTV_HOST_PREFILTER_STRATUM_MIN_SAMPLE
        IPTV_HOST_PREFILTER_TIMEOUT IPTV_HTTP_KEEPALIVE_SECONDS IPTV_HTTP_MAX_BYTES
        IPTV_HTTP_MAX_PER_HOST IPTV_HTTP_PREFLIGHT IPTV_HTTP_PREFLIGHT_BATCH_DEADLINE
        IPTV_HTTP_PREFLIGHT_BATCH_SIZE IPTV_HTTP_PREFLIGHT_MAX_CONNECTIONS
        IPTV_HTTP_PREFLIGHT_MAX_PER_HOST IPTV_HTTP_PREFLIGHT_REQUEUE_MAX_WAIT
        IPTV_HTTP_PREFLIGHT_SKIP_REQUEUE_ROUNDS IPTV_HTTP_PREFLIGHT_STREAM
        IPTV_HTTP_PREFLIGHT_TIMEOUT IPTV_HTTP_RETRIES IPTV_HTTP_RETRY_BUDGET_PER_HOST
        IPTV_INCREMENTAL_INGEST IPTV_PROBE_CODEC_TIMEOUT IPTV_RESOURCE_MAX_SAMPLES
        IPTV_RESOURCE_SAMPLE_SECONDS IPTV_REVIVAL_PROBE_MAX_BYTES IPTV_RUN_STALE_HOURS
        IPTV_SLOW_LANE IPTV_SLOW_LANE_MAX_SUCCESS_PCT IPTV_SLOW_LANE_MIN_AVG_SECONDS
        IPTV_SLOW_LANE_MIN_FAILS IPTV_SLOW_LANE_RUNS IPTV_SLOW_START_LANE
        IPTV_SLOW_START_MIN_AVG_SECONDS IPTV_SLOW_START_MIN_VALID
        IPTV_SOURCE_EMPTIED_MIN_LINES IPTV_SOURCE_MAX_ENTRIES IPTV_TIMEOUT
        IPTV_TRANSCODE_HLS_KEEP IPTV_TRANSCODE_HLS_SEG_DURATION IPTV_TRANSCODE_TIMEOUT
        IPTV_UNTESTED_GRACE_RUNS IPTV_USER_AGENT IPTV_VALIDATION_INFLIGHT_FACTOR
        IPTV_WORKERS
        """,
}
