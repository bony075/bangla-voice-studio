"""What each engine is, needs and can do. Only controls the model really implements are listed."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths


@dataclass(frozen=True)
class Param:
    key: str
    label: str
    default: float
    low: float
    high: float
    step: float
    help: str


@dataclass(frozen=True)
class EngineSpec:
    id: str
    name: str
    summary: str
    license: str
    commercial_use: bool
    source: str
    revision: str
    env: str
    worker: str
    files: tuple            # required files, relative to models/
    load_params: dict       # values starting with "models/" become absolute paths
    sample_rate: int
    max_chars: int          # chunk size that keeps quality stable
    max_reference_s: float  # longest reference the model really uses
    needs_transcript: bool
    multi_reference: bool
    watermark: str | None
    ram_mb: int             # measured peak of the worker process, including memory-mapped model files
    params: tuple = ()
    presets: dict = field(default_factory=dict)  # mode -> {"load": {...}, "params": {...}, "takes": int, "verify": bool}
    batches: bool = False   # its worker speaks several sentences at once and can measure the computer it runs on
    status: str = "validated"
    fetch: tuple = ()       # names in models.SOURCES
    download_mb: int = 0
    notes: str = ""

    def missing(self) -> list[str]:
        gone = [f for f in self.files if not (paths.MODELS / f).is_file()]
        if not paths.env_python(self.env).exists():
            gone.insert(0, f"environment '{self.env}'")
        return gone

    @property
    def installed(self) -> bool:
        return not self.missing()

    def resolve(self, mode: str) -> dict:
        p = {**self.load_params, **self.presets.get(mode, {}).get("load", {})}
        return {k: str(paths.MODELS / v[7:]) if isinstance(v, str) and v.startswith("models/") else v for k, v in p.items()}

    def params_for(self, mode: str, overrides: dict | None = None) -> dict:
        out = {p.key: p.default for p in self.params}
        out.update(self.presets.get(mode, {}).get("params", {}))
        known = {p.key: p for p in self.params}
        for k, v in (overrides or {}).items():
            if k not in known:
                raise ValueError(f"{self.name} has no setting called '{k}'")
            v = float(v)
            if not known[k].low <= v <= known[k].high:
                raise ValueError(f"{known[k].label} must be between {known[k].low} and {known[k].high}")
            out[k] = v
        return out


MODES = {"max": "Maximum Quality", "balanced": "Balanced", "fast": "Fast"}
# "auto" in the API: Balanced, or Fast on a computer that was measured to be slow (see Studio.default_mode).
AUTO = "auto"

_CHATTERBOX_PARAMS = (
    Param("exaggeration", "Expressiveness", 0.5, 0.25, 1.2, 0.05, "How strongly emotion is carried. High values can sound unstable."),
    Param("cfg_weight", "Guidance", 0.5, 0.0, 1.0, 0.05, "How closely the speech follows the text and voice."),
    Param("temperature", "Variation", 0.5, 0.1, 1.2, 0.05, "Low is steady, high is livelier but riskier."),
    Param("repetition_penalty", "Repetition control", 1.5, 1.0, 2.5, 0.05, "Suppresses stuck or repeated sounds."),
)
_CB_PRESETS = {
    # Decoder cost is steps x (reference + new audio). See "Speed" in BENCHMARK_REPORT.md for what each setting costs and changes.
    "max": {"params": {"cfm_steps": 10, "prompt_seconds": 10, "joint": 0}, "takes": 4, "verify": True},
    "balanced": {"params": {"cfm_steps": 6, "prompt_seconds": 10, "joint": 0}, "takes": 1, "verify": False},
    "fast": {"params": {"cfm_steps": 3, "prompt_seconds": 5, "joint": 1}, "takes": 1, "verify": False},
}


def _fast(gguf):
    """Balanced and Fast run the text model from the 8-bit file: about half the time per step and
    0.5 GB less memory, with the same next-sound choice 98% of the time. Maximum Quality keeps full precision."""
    return {**_CB_PRESETS, **{m: {**_CB_PRESETS[m], "load": {"gguf_path": gguf}} for m in ("balanced", "fast")}}


ENGINES = {e.id: e for e in (
    EngineSpec(
        id="banglabox", name="BanglaBox", summary="Chatterbox adapted to Bangladeshi Bangla on a 300,782-clip corpus.",
        license="MIT", commercial_use=True, source="EMTIAZZ/banglabox-bangladeshi-bangla-tts", revision="b3766b4afae25fed3f6a23d81899d8f5ab3c3da3",
        env="chatterbox", worker="chatterbox_worker.py",
        files=("banglabox/t3_banglabox_merged.safetensors", "banglabox/t3-f16.gguf", "banglabox/pretrained_models/s3gen.safetensors",
               "banglabox/pretrained_models/ve.safetensors", "banglabox/pretrained_models/tokenizer.json"),
        load_params={"code_dir": "models/banglabox/inference", "base_dir": "models/banglabox/pretrained_models",
                     "t3_path": "models/banglabox/t3_banglabox_merged.safetensors", "gguf_path": "models/banglabox/t3-f16.gguf", "text_prefix": "[bn]"},
        sample_rate=24000, max_chars=180, max_reference_s=10, needs_transcript=False, multi_reference=True, watermark="Perth (Resemble AI)",
        ram_mb=4100, batches=True, params=_CHATTERBOX_PARAMS, presets=_fast("models/banglabox/t3-q8_0.gguf"), fetch=("banglabox",), download_mb=3500,
        notes="The published script overwrites the repaired letter খ with ক. This app keeps the repair, so খাবার is not read as কাবার."),
    EngineSpec(
        id="chatterbox888k", name="Bangla Chatterbox 888k", summary="Chatterbox with the text model fully fine-tuned on Bangla (888k steps).",
        license="MIT", commercial_use=True, source="EMTIAZZ/bangladeshi-bangla-tts-chatterbox-888k", revision="37fdafff1d2558c9f70a3a0a4c74bb1b08a00549",
        env="chatterbox", worker="chatterbox_worker.py",
        files=("chatterbox888k/t3_bangla_888k.safetensors", "chatterbox888k/t3-f16.gguf", "chatterbox888k/tokenizer.json",
               "banglabox/pretrained_models/s3gen.safetensors", "banglabox/pretrained_models/ve.safetensors"),
        load_params={"code_dir": "models/banglabox/inference", "base_dir": "models/banglabox/pretrained_models", "tokenizer": "models/chatterbox888k/tokenizer.json",
                     "t3_path": "models/chatterbox888k/t3_bangla_888k.safetensors", "gguf_path": "models/chatterbox888k/t3-f16.gguf"},
        sample_rate=24000, max_chars=180, max_reference_s=10, needs_transcript=False, multi_reference=True, watermark="Perth (Resemble AI)",
        ram_mb=4500, batches=True, params=tuple(dataclasses.replace(p, default={"temperature": 0.3, "repetition_penalty": 1.2}.get(p.key, p.default)) for p in _CHATTERBOX_PARAMS),
        presets=_CB_PRESETS, fetch=("banglabox", "chatterbox888k"), download_mb=5700,
        notes="Not recommended: in this app's benchmark a speech recogniser misheard about half of what it said (BanglaBox: under 1%). "
              "Kept for comparison. Fast uses the full-precision file because 8-bit changed this model's choices too much."),
    EngineSpec(
        id="omnivoice", name="OmniVoice", summary="Multilingual diffusion model covering 600+ languages, not specific to Bangladesh.",
        license="CC-BY-NC-4.0 (weights), Apache-2.0 (code)", commercial_use=False, source="k2-fsa/OmniVoice", revision="3fc979d1cd72492cd679c5ac2611e0d7ac047ba1",
        env="omnivoice", worker="omnivoice_worker.py",
        files=("omnivoice/model.safetensors", "omnivoice/config.json", "omnivoice/audio_tokenizer/model.safetensors"),
        load_params={"model_dir": "models/omnivoice"},
        sample_rate=24000, max_chars=160, max_reference_s=10, needs_transcript=True, multi_reference=False, watermark=None, ram_mb=4900,
        params=(Param("guidance_scale", "Guidance", 2.0, 0.0, 5.0, 0.1, "How closely the speech follows the text and voice."),
                Param("speed", "Speed", 1.0, 0.7, 1.4, 0.05, "Native speaking rate.")),
        presets={"max": {"params": {"num_step": 32}, "takes": 2, "verify": True}, "balanced": {"params": {"num_step": 24}}, "fast": {"params": {"num_step": 12}}},
        fetch=("omnivoice",), download_mb=3300),
    EngineSpec(
        id="indicf5", name="IndicF5 Bangladeshi", summary="AI4Bharat's IndicF5 (F5-TTS) fine-tuned on Bangladeshi Bangla by a community author.",
        license="MIT (fine-tune card); base IndicF5 weights are gated by AI4Bharat", commercial_use=False, source="actorcritic/IndicF5_Bangladeshi",
        revision="5b97c408b498c90e3d8bd2284455ddf7dbd9d675", env="f5", worker="f5_worker.py",
        files=("indicf5_bd/model.safetensors", "indicf5_bd/vocab.txt", "vocos/config.yaml", "vocos/pytorch_model.bin"),
        load_params={"weights": "models/indicf5_bd/model.safetensors", "vocab": "models/indicf5_bd/vocab.txt", "vocos": "models/vocos"},
        sample_rate=24000, max_chars=150, max_reference_s=12, needs_transcript=True, multi_reference=False, watermark=None, ram_mb=3200,
        params=(Param("guidance_scale", "Guidance", 2.0, 0.0, 5.0, 0.1, "How closely the speech follows the text and voice."),
                Param("speed", "Speed", 1.0, 0.7, 1.4, 0.05, "Native speaking rate (changes the planned length).")),
        presets={"max": {"params": {"num_step": 32}, "takes": 2, "verify": True}, "balanced": {"params": {"num_step": 24}}, "fast": {"params": {"num_step": 16}}},
        fetch=("indicf5_bd", "vocos"), download_mb=5500,
        notes="Very slow on a CPU. Its model card does not say what data it was trained on. Treat commercial use as unclear."),
)}


def get(engine_id: str) -> EngineSpec:
    try:
        return ENGINES[engine_id]
    except KeyError:
        raise ValueError(f"Unknown engine '{engine_id}'. Available: {', '.join(ENGINES)}") from None
