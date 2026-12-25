import dataclasses
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bangla_voice.engines import registry
from bangla_voice.studio import Studio

FAKE = dataclasses.replace(registry.ENGINES["banglabox"], id="fake", name="Fake", env="app", worker=str(Path(__file__).parent / "fake_worker.py"),
                           files=(), load_params={}, ram_mb=100, max_chars=80,
                           presets={"max": {"takes": 1, "verify": False}, "balanced": {}, "fast": {}})


def speechlike(sr=24000, seconds=8.0, noise=0.0005, seed=0):
    """Voiced bursts separated by pauses, enough for the level and silence logic."""
    rng, t = np.random.default_rng(seed), np.arange(int(sr * seconds)) / sr
    voice = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 30)) * 0.12
    gate = ((t % 1.6) < 1.2).astype(float)
    return (voice * gate + noise * rng.standard_normal(len(t))).astype(np.float32)


@pytest.fixture
def recording(tmp_path):
    p = tmp_path / "my voice.wav"
    sf.write(p, speechlike(), 24000)
    return p


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setitem(registry.ENGINES, "fake", FAKE)
    s = Studio(tmp_path / "data")
    yield s
    s.close()


@pytest.fixture
def voice(studio, recording):
    return studio.create_voice("রহিম", [recording], consent=True, transcript="আমার নাম রহিম।")
