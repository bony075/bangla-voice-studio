import numpy as np
import pytest
import soundfile as sf
from conftest import speechlike

from bangla_voice import audio as A


@pytest.mark.parametrize("ext, args", [("wav", []), ("mp3", []), ("flac", []), ("m4a", ["-c:a", "aac"])])
def test_reads_every_promised_format(tmp_path, recording, ext, args):
    p = tmp_path / f"x.{ext}"
    A._ffmpeg(["-y", "-i", str(recording), *args, str(p)])
    x, sr = A.load(p)
    assert sr == 24000 and abs(len(x) / sr - 8) < 0.2


def test_bad_files_give_clear_errors(tmp_path):
    p = tmp_path / "x.wav"
    p.write_bytes(b"not audio")
    with pytest.raises(A.AudioError, match="not a readable"):
        A.load(p)
    with pytest.raises(A.AudioError, match="not found"):
        A.load(tmp_path / "none.wav")
    with pytest.raises(A.AudioError, match="Unsupported"):
        A.load(__file__)


def test_analysis_sees_noise_clipping_and_length():
    assert A.analyze(speechlike(), 24000).verdict == "good"
    noisy = A.analyze(speechlike(noise=0.05), 24000)
    assert noisy.snr_db < A.analyze(speechlike(), 24000).snr_db and noisy.verdict != "good"
    assert A.analyze(np.clip(speechlike() * 8, -0.99, 0.99), 24000).clipped_pct > 0.1
    assert A.analyze(speechlike(seconds=2), 24000).verdict == "poor"


def test_preparation_keeps_the_original(recording, tmp_path):
    before = recording.read_bytes()
    a = A.prepare_reference(recording, tmp_path / "p.wav", max_s=5)
    assert recording.read_bytes() == before and 2 < a.duration_s <= 5.1


def test_join_uses_exact_pauses_without_clicks():
    sr, tone = 24000, 0.3 * np.sin(2 * np.pi * 200 * np.arange(24000) / 24000)
    x = A.join([tone, tone], sr, [0.5])
    assert abs(len(x) / sr - 2.5) < 0.05
    assert np.abs(np.diff(x)).max() < 0.03


@pytest.mark.parametrize("fmt", ["wav", "mp3", "flac"])
def test_export_is_playable_and_tagged(tmp_path, recording, fmt):
    r = A.export(recording, tmp_path / f"out.{fmt}", bitrate_kbps=320)
    info = A.probe(r["path"])
    assert abs(info["duration_s"] - 8) < 0.2
    tags = A._ffmpeg(["-i", r["path"], "-f", "ffmetadata", "-"]).decode()
    assert "AI-generated" in tags


def test_export_rejects_other_formats(tmp_path, recording):
    with pytest.raises(A.AudioError):
        A.export(recording, tmp_path / "out.sh")


def test_level_never_clips():
    assert np.abs(A.set_speech_level(speechlike() * 3, 24000, 0.0)).max() <= 0.9
