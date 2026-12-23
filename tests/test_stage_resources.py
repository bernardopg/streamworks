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
