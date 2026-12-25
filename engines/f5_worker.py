"""IndicF5 fine-tuned on Bangladeshi Bangla (F5-TTS, flow matching). Needs the words spoken in the reference."""
import re
import sys
import types
from importlib.util import find_spec
from pathlib import Path

from worker_sdk import serve, write_wav

import numpy as np
import soundfile as sf
import torch

# f5_tts.model's own __init__ pulls in the trainer and its logging services. Only the network is needed.
import f5_tts
_pkg = types.ModuleType("f5_tts.model")
_pkg.__path__ = [str(Path(f5_tts.__path__[0]) / "model")]
sys.modules["f5_tts.model"] = _pkg
from f5_tts.model.backbones.dit import DiT  # noqa: E402
from f5_tts.model.cfm import CFM  # noqa: E402
from f5_tts.model.utils import get_tokenizer  # noqa: E402

SR, HOP, RMS = 24000, 256, 0.1


class F5:
    def load(self, p, job):
        from safetensors.torch import load_file
        from vocos import Vocos
        job.progress(0.1, "loading")
        chars, size = get_tokenizer(p["vocab"], "custom")
        net = DiT(dim=1024, depth=22, heads=16, ff_mult=2, text_dim=512, conv_layers=4, text_mask_padding=False, pe_attn_head=1, text_num_embeds=size, mel_dim=100)
        self.model = CFM(transformer=net, vocab_char_map=chars, odeint_kwargs={"method": "euler"},
                         mel_spec_kwargs=dict(n_fft=1024, hop_length=HOP, win_length=1024, n_mel_channels=100, target_sample_rate=SR, mel_spec_type="vocos"))
        sd = load_file(p["weights"])
        res = self.model.load_state_dict(sd, strict=False)
        lost = [k for k in res.missing_keys if not k.startswith("mel_spec.")]
        if lost or res.unexpected_keys:
            raise RuntimeError(f"These weights do not fit the model: missing {lost[:3]}, unexpected {res.unexpected_keys[:3]}")
        self.model.eval()
        self.vocos = Vocos.from_hparams(str(Path(p["vocos"]) / "config.yaml"))
        self.vocos.load_state_dict(torch.load(Path(p["vocos"]) / "pytorch_model.bin", map_location="cpu", weights_only=True), strict=False)
        self.vocos.eval()
        self.chars = chars
        return {"device": "cpu", "sample_rate": SR}

    def synthesize(self, req, job):
        p, ref_text = req.get("params", {}), (req.get("reference_text") or "").strip()
        if not ref_text:
            raise ValueError("This engine needs the words spoken in the reference recording.")
        x, sr = sf.read(req["references"][0], dtype="float32")
        if sr != SR:
            import torchaudio
            x = torchaudio.functional.resample(torch.from_numpy(x), sr, SR).numpy()
        rms = float(np.sqrt(np.mean(x ** 2)))
        ref = torch.from_numpy(x * (RMS / rms if 0 < rms < RMS else 1.0))[None]
        ref_text = re.sub(r"[।.!?]*$", "। ", ref_text)
        text = req["text"].strip()
        unknown = sorted({c for c in text if c not in self.chars})
        ref_frames = ref.shape[-1] // HOP
        size = lambda t: len(t.encode()) + 3 * len(re.findall(r"[,;।!?]", t))  # the duration rule of F5-TTS
        speed = float(p.get("speed", 1.0))
        duration = ref_frames + int(ref_frames / size(ref_text) * size(text) / speed)
        steps, n = int(p.get("num_step", 32)), 0

        def tick(*_):
            nonlocal n
            job.check()
            n += 1
            job.progress(0.05 + 0.9 * n / steps, "synthesizing")
        hook = self.model.transformer.register_forward_pre_hook(tick)
        try:
            with torch.inference_mode():
                mel, _ = self.model.sample(cond=ref, text=[list(ref_text + text)], duration=duration, steps=steps, cfg_strength=float(p.get("guidance_scale", 2.0)),
                                           sway_sampling_coef=-1.0, seed=int(req.get("seed") or 0))
                wav = self.vocos.decode(mel[:, ref_frames:].float().permute(0, 2, 1))[0].numpy()
        finally:
            hook.remove()
            self.model.transformer.clear_cache()
        if 0 < rms < RMS:
            wav = wav * (rms / RMS)
        return {**write_wav(req["out_path"], wav, SR), "truncated": duration > 4096, "unknown_characters": unknown}


serve(F5())
