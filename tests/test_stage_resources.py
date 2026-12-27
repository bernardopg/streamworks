from stage_resources import StageResources


def test_sampling_keeps_stage_max_separate_from_container_peak(tmp_path):
    (tmp_path / "memory.current").write_text("42")
    (tmp_path / "memory.peak").write_text("99")
    sampler = StageResources(tmp_path)
    sampler.start()
    (tmp_path / "memory.current").write_text("21")
    (tmp_path / "memory.swap.current").write_text("7")
    assert sampler.finish() == {
        "container_peak_bytes": 99,
        "memory_sample_max_bytes": 42,
        "swap_sample_max_bytes": 7,
    }


def test_unavailable_metrics_and_thread_exhaustion_are_nonfatal(tmp_path, monkeypatch):
    (tmp_path / "memory.current").write_text("max")
    sampler = StageResources(tmp_path)
    sampler.start()
    assert sampler.finish() == {}
    (tmp_path / "memory.current").write_text("81")

    def fail(_):
        raise RuntimeError("no threads")

    monkeypatch.setattr("threading.Thread.start", fail)
    sampler = StageResources(tmp_path)
    sampler.start()
    assert sampler.finish() == {"memory_sample_max_bytes": 81}


def test_cpu_stage_delta_and_throttling(tmp_path, monkeypatch):
    import stage_resources
    from types import SimpleNamespace

    ticks = iter([0, 2_000_000_000])
    monkeypatch.setattr(
        stage_resources, "time", SimpleNamespace(monotonic_ns=lambda: next(ticks))
    )
    (tmp_path / "cpu.max").write_text("1000000 100000")
    stat = tmp_path / "cpu.stat"
    stat.write_text("usage_usec 200\nthrottled_usec 5\nnr_throttled 3")
    sampler = StageResources(tmp_path)
    sampler.start()
    stat.write_text("usage_usec 16000200\nthrottled_usec 105\nnr_throttled 5")
    assert sampler.finish() == dict(
        cpu_usage_us=16000000,
        cpu_mean_millicores=8000,
        cpu_quota_millicores=10000,
        cpu_throttled_us=100,
        cpu_throttled_events=2,
    )


def test_periodic_sample_keeps_transient_peak(tmp_path, monkeypatch):
    current = tmp_path / "memory.current"
    sampler = StageResources(tmp_path)
    values = iter([90, 10])

    def wait(_timeout):
        value = next(values)
        current.write_text(str(value))
        return value == 10

    monkeypatch.setattr(sampler._stop, "wait", wait)
    sampler._collect()
    assert sampler.finish() == {"memory_sample_max_bytes": 90}


def test_cpu_reset_discards_invalid_delta(tmp_path):
    stat = tmp_path / "cpu.stat"
    stat.write_text("usage_usec 500")
    sampler = StageResources(tmp_path)
    sampler.start()
    stat.write_text("usage_usec 2")
    assert sampler.finish() == {}
