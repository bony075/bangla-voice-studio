"""Audio I/O, reference analysis/preparation, joining and export. Originals are never modified."""
from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

READABLE = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".webm"}


class AudioError(Exception):
    """A problem with an audio file, worded for the user."""


def _ffmpeg(args: list[str], data: bytes | None = None) -> bytes:
    try:
        p = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", *args] if data is None
                           else ["ffmpeg", "-hide_banner", "-loglevel", "error", *args], capture_output=True,
                           **({"stdin": subprocess.DEVNULL} if data is None else {"input": data}))
    except FileNotFoundError:
        raise AudioError("FFmpeg is not installed. It is needed for MP3/M4A files and MP3 export.") from None
    if p.returncode:
        raise AudioError("FFmpeg failed: " + p.stderr.decode(errors="replace").strip()[-400:])
    return p.stdout


def probe(path) -> dict:
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                            "stream=sample_rate,channels,codec_name:format=duration", "-of", "json", str(path)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise AudioError("FFmpeg (ffprobe) is not installed.") from None
    info = json.loads(p.stdout or "{}")
    if p.returncode or not info.get("streams"):
        raise AudioError(f"{Path(path).name} is not a readable audio file.")
    s = info["streams"][0]
    return {"sample_rate": int(s["sample_rate"]), "channels": int(s["channels"]), "codec": s["codec_name"],
            "duration_s": float(info.get("format", {}).get("duration") or 0)}


def load(path, sample_rate: int | None = None) -> tuple[np.ndarray, int]:
    """Decode any supported file to mono float32, at its own rate unless one is given."""
    path = Path(path)
    if not path.is_file():
        raise AudioError(f"File not found: {path}")
    if path.suffix.lower() not in READABLE:
        raise AudioError(f"Unsupported audio format '{path.suffix}'. Use WAV, MP3, FLAC or M4A.")
    sr = sample_rate or probe(path)["sample_rate"]
    raw = _ffmpeg(["-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"])
    x = np.frombuffer(raw, dtype="<f4").copy()
    if x.size == 0:
        raise AudioError(f"{path.name} contains no audio.")
    if not np.isfinite(x).all():
        raise AudioError(f"{path.name} contains invalid samples.")
    return x, sr


def db(v: float) -> float:
    return float(20 * np.log10(max(float(v), 1e-9)))


def frame_levels(x, sr, ms=30) -> np.ndarray:
    n = max(1, int(sr * ms / 1000))
    m = len(x) // n
    if m == 0:
        return np.array([db(np.sqrt(np.mean(x**2)))])
    return 20 * np.log10(np.maximum(np.sqrt(np.mean(x[:m * n].reshape(m, n) ** 2, axis=1)), 1e-9))


def speech_mask(levels) -> np.ndarray:
    """Frames that are probably speech: well above the noise floor and near the loud part."""
    floor, loud = np.percentile(levels, 10), np.percentile(levels, 95)
    return levels > max(loud - 30, min(floor + 8, loud - 10))


@dataclass
class Analysis:
    duration_s: float
    speech_s: float
    sample_rate: int
    peak_db: float
    speech_level_db: float
    noise_floor_db: float
    snr_db: float
    clipped_pct: float
    bandwidth_hz: int
    silence_pct: float
    longest_pause_s: float
    verdict: str = "good"                       # good | usable | poor
    issues: list = field(default_factory=list)  # [(severity, message), ...]

    def to_dict(self):
        return asdict(self)


def analyze(x: np.ndarray, sr: int) -> Analysis:
    lv = frame_levels(x, sr)
    sp = speech_mask(lv)
    quiet = lv[~sp] if (~sp).any() else lv
    level, floor = float(np.percentile(lv[sp], 50)) if sp.any() else -90.0, float(np.percentile(quiet, 30))
    peak = float(np.abs(x).max())
    run = best = 0
    for s in sp:
        run = 0 if s else run + 1
        best = max(best, run)
    # Clipping: runs of samples pinned at the recording's own maximum.
    pinned = np.abs(x) >= max(peak * 0.999, 0.5)
    clipped = 100 * float((pinned[1:] & pinned[:-1]).mean()) if len(x) > 1 else 0.0
    # Bandwidth: highest frequency still within 50 dB of the strongest band.
    n = 4096
    if len(x) >= n:
        segs = np.lib.stride_tricks.sliding_window_view(x, n)[:: n // 2]
        spec = np.zeros(n // 2 + 1)
        for i in range(0, len(segs), 64):
            spec += (np.abs(np.fft.rfft(segs[i:i + 64] * np.hanning(n), axis=1)) ** 2).sum(0)
        s_db = 10 * np.log10(np.convolve(spec, np.ones(9) / 9, "same") + 1e-12)
        bandwidth = int(np.nonzero(s_db > s_db.max() - 65)[0][-1] * sr / n)
    else:
        bandwidth = sr // 2
    a = Analysis(round(len(x) / sr, 2), round(float(sp.sum()) * 0.03, 2), sr, round(db(peak), 1), round(level, 1), round(floor, 1),
                 round(level - floor, 1), round(clipped, 3), bandwidth, round(100 * float((~sp).mean()), 1), round(best * 0.03, 2))
    add = lambda sev, msg: a.issues.append((sev, msg))
    if a.speech_s < 3:
        add("poor", "Less than 3 seconds of speech. Record 6-15 seconds.")
    elif a.speech_s < 6:
        add("usable", "Short sample. 6-15 seconds of speech usually clones better.")
    if a.snr_db < 15:
        add("poor", "Strong background noise. Record in a quiet room, close to the microphone.")
    elif a.snr_db < 25:
        add("usable", "Some background noise is audible and may be copied into the cloned voice.")
    if a.clipped_pct > 0.1:
        add("poor", "The recording is clipped (distorted). Lower the microphone level and record again.")
    elif a.clipped_pct > 0.01:
        add("usable", "A few peaks are clipped.")
    if a.speech_level_db < -38:
        add("usable", "The recording is quiet.")
    if a.sample_rate < 16000 or a.bandwidth_hz < 5000:
        add("usable", "Low bandwidth, like a phone call. The clone will sound equally muffled.")
    if a.longest_pause_s > 1.5:
        add("usable", "There are long pauses; trimming them usually helps.")
    sev = {s for s, _ in a.issues}
    a.verdict = "poor" if "poor" in sev else "usable" if "usable" in sev else "good"
    return a


def trim_silence(x, sr, keep_s=0.15):
    sp = np.nonzero(speech_mask(frame_levels(x, sr)))[0]
    if not len(sp):
        return x
    n = int(sr * 0.03)
    return x[max(0, sp[0] * n - int(keep_s * sr)): min(len(x), (sp[-1] + 1) * n + int(keep_s * sr))]


def shorten_pauses(x, sr, longest_s=0.5):
    """Cut the middle out of long pauses, cross-fading so the cut is inaudible."""
    n = int(sr * 0.03)
    sp = speech_mask(frame_levels(x, sr))
    out, i, fade = [], 0, int(0.01 * sr)
    half = int(longest_s * sr / 2)
    pos = 0
    while i < len(sp):
        if sp[i]:
            i += 1
            continue
        j = i
        while j < len(sp) and not sp[j]:
            j += 1
        a, b = i * n, j * n
        if b - a > 2 * half + fade and i > 0 and j < len(sp):
            left, right = x[pos:a + half + fade].copy(), x[b - half:b - half + fade]
            ramp = np.linspace(0, 1, fade, dtype=np.float32)
            left[-fade:] = left[-fade:] * (1 - ramp) + right * ramp
            out.append(left)
            pos = b - half + fade
        i = j
    out.append(x[pos:])
    return np.concatenate(out)


def best_segment(x, sr, target_s: float):
    """Window of at most target_s that starts and ends in pauses and has the most, steadiest speech."""
    if len(x) <= target_s * sr:
        return x
    n = int(sr * 0.03)
    lv = frame_levels(x, sr)
    sp = speech_mask(lv)
    quiet = [0] + [i for i in range(1, len(sp) - 1) if not sp[i] and not sp[i - 1]] + [len(sp)]
    q = np.array(quiet)
    span, best = int(target_s / 0.03), None
    for a in quiet:
        ends = q[(q > a + span * 0.6) & (q <= a + span)]
        if not len(ends):
            continue
        b = int(ends[-1])
        voiced = sp[a:b]
        if not voiced.any():
            continue
        score = voiced.sum() - 4 * float(np.std(lv[a:b][voiced]))
        if best is None or score > best[0]:
            best = (score, a, b)
    if best is None:  # continuous speech with no pause to cut at
        return x[: int(target_s * sr)]
    return x[best[1] * n: best[2] * n]


def set_speech_level(x, sr, target_db=-20.0, ceiling_db=-1.0):
    """One constant gain, so dynamics and emotion are untouched. Never drives peaks over the ceiling."""
    lv = frame_levels(x, sr)
    sp = speech_mask(lv)
    gain = target_db - (float(np.percentile(lv[sp], 50)) if sp.any() else target_db)
    gain = min(gain, ceiling_db - db(np.abs(x).max()))
    return (x * 10 ** (gain / 20)).astype(np.float32)


def denoise(x, sr):
    """Gentle FFT noise reduction (FFmpeg afftdn). Optional: it can dull the voice."""
    raw = _ffmpeg(["-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-af", "afftdn=nr=8:nt=w", "-f", "f32le", "-"], x.astype("<f4").tobytes())
    return np.frombuffer(raw, dtype="<f4").copy()


def prepare_reference(src, dst, *, start=None, end=None, trim=True, normalize=True, noise_reduction=False, max_s=None) -> Analysis:
    """Write a prepared copy of `src` to `dst` and analyse it."""
    x, sr = load(src)
    if start is not None or end is not None:
        x = x[int((start or 0) * sr): int(end * sr) if end else None]
        if len(x) < sr * 0.5:
            raise AudioError("The selected part is shorter than half a second.")
    if noise_reduction:
        x = denoise(x, sr)
    if trim:
        x = shorten_pauses(trim_silence(x, sr), sr)
    if max_s:
        x = best_segment(x, sr, max_s)
    if normalize:
        x = set_speech_level(x, sr)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(dst), x, sr, subtype="PCM_24")
    return analyze(x, sr)


def join(parts, sr, pauses, edge_db=-45.0):
    """Join chunks. Each chunk's own edge silence is replaced by exactly the requested pause."""
    out, fade = [], max(1, int(0.008 * sr))
    for i, x in enumerate(parts):
        x = np.asarray(x, dtype=np.float32)
        lv = frame_levels(x, sr, 10)
        loud = np.nonzero(lv > max(edge_db, lv.max() - 45))[0]
        n = int(sr * 0.01)
        if len(loud):
            x = x[max(0, (loud[0] - 4) * n): min(len(x), (loud[-1] + 9) * n)]
        x = x.copy()
        k = min(fade, len(x) // 2)
        if k:
            ramp = np.linspace(0, 1, k, dtype=np.float32)
            x[:k] *= ramp
            x[-k:] *= ramp[::-1]
        out.append(x)
        if i < len(parts) - 1:
            out.append(np.zeros(int(pauses[i] * sr), dtype=np.float32))
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def match_levels(parts, sr, limit_db=6.0):
    """Even out loudness between chunks with one gain per chunk."""
    levels = []
    for x in parts:
        lv = frame_levels(x, sr)
        levels.append(float(np.percentile(lv[speech_mask(lv)], 50)) if speech_mask(lv).any() else None)
    known = [v for v in levels if v is not None]
    if len(known) < 2:
        return list(parts)
    ref = float(np.median(known))
    return [x if v is None else x * 10 ** (float(np.clip(ref - v, -limit_db, limit_db)) / 20) for x, v in zip(parts, levels)]


def export(src, dst, *, bitrate_kbps=192, sample_rate=None, normalize=False, trim=False, title=None) -> dict:
    """Export a generated WAV as WAV, MP3 or FLAC, tagged as AI-generated."""
    dst = Path(dst)
    fmt = dst.suffix.lower()
    if fmt not in (".wav", ".mp3", ".flac"):
        raise AudioError("Choose WAV, MP3 or FLAC for export.")
    if fmt == ".mp3" and bitrate_kbps not in (96, 128, 160, 192, 256, 320):
        raise AudioError("MP3 bitrate must be 96, 128, 160, 192, 256 or 320 kbps.")
    x, sr = sf.read(str(src), dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    if trim:
        x = trim_silence(x, sr, 0.05)
    if normalize:
        x = set_speech_level(x, sr, -18.0)
    peak = float(np.abs(x).max())
    if peak > 0.999:
        x = x * (0.97 / peak)  # clipping prevention
    dst.parent.mkdir(parents=True, exist_ok=True)
    # 24 kHz is valid for MP3 only up to 160 kbps (MPEG-2); higher rates need 44.1/48 kHz.
    out_sr = sample_rate or (48000 if fmt == ".mp3" and bitrate_kbps > 160 else sr)
    codec = {".wav": ["-c:a", "pcm_s16le"], ".flac": ["-c:a", "flac", "-sample_fmt", "s32"],
             ".mp3": ["-c:a", "libmp3lame", "-b:a", f"{bitrate_kbps}k"]}[fmt]
    tmp = dst.with_name(f".{dst.stem}.partial{fmt}")
    _ffmpeg(["-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-ar", str(out_sr), *codec,
             "-metadata", "comment=AI-generated speech (Bangla Voice Studio)", *(["-metadata", f"title={title}"] if title else []), str(tmp)],
            x.astype("<f4").tobytes())
    tmp.replace(dst)
    return {"path": str(dst), "sample_rate": out_sr, "duration_s": round(len(x) / sr, 3), "bytes": dst.stat().st_size}


def peaks(path, buckets=800) -> list[float]:
    """Waveform overview for drawing."""
    x, _ = load(path, 16000)
    edges = np.linspace(0, len(x), buckets + 1).astype(int)
    return [round(float(np.abs(x[a:b]).max()) if b > a else 0.0, 4) for a, b in zip(edges[:-1], edges[1:])]


def edit(src, dst, *, start=0.0, end=None, gain_db=0.0, fade_in=0.0, fade_out=0.0, speed=1.0, normalize=False, trim=False) -> dict:
    """Simple non-destructive edits, written to a new file. Speed here is audio post-processing, not the voice model."""
    if not 0.5 <= speed <= 2.0:
        raise AudioError("Speed must be between 0.5 and 2.")
    x, sr = load(src)
    x = x[int(max(0, start) * sr): int(end * sr) if end else None]
    if len(x) < sr * 0.05:
        raise AudioError("The selected part is empty.")
    if trim:
        x = shorten_pauses(trim_silence(x, sr), sr, 0.8)
    if speed != 1.0:
        raw = _ffmpeg(["-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-af", f"atempo={speed:.4f}", "-f", "f32le", "-"], x.astype("<f4").tobytes())
        x = np.frombuffer(raw, dtype="<f4").copy()
    if normalize:
        x = set_speech_level(x, sr, -18.0)
    x = x * 10 ** (float(np.clip(gain_db, -40, 24)) / 20)
    for seconds, part in ((fade_in, "in"), (fade_out, "out")):
        n = min(len(x), int(max(0.0, seconds) * sr))
        if n:
            ramp = np.linspace(0, 1, n, dtype=np.float32)
            if part == "in":
                x[:n] *= ramp
            else:
                x[-n:] *= ramp[::-1]
    peak = float(np.abs(x).max())
    if peak > 0.98:
        x = x * (0.98 / peak)
    sf.write(str(dst), x, sr, subtype="PCM_24")
    return {"path": str(dst), "sample_rate": sr, "duration_s": round(len(x) / sr, 2)}
