"""Chatterbox-family engine (BanglaBox, Bangladeshi 888k fine-tune). Runs in envs/chatterbox.

Uses the upstream model code and weights. Three things differ, all for speed (measurements are in
BENCHMARK_REPORT.md):
- The T3 token loop speaks several sentences at once. On a processor it runs in llama.cpp; the F16
  file reproduces the PyTorch fp32 logits.
- The decoder skips the guidance pass of its first step, which only adds error.
- The decoder can use the last few seconds of the reference and render several sentences together.

A CUDA graphics card is used when PyTorch can really run on it. It renders the sound. The text model runs where it was
measured to be faster; on the processor, it already speaks the next sentences while the card renders the current ones.
Any failure of the card falls back to the processor.
"""
import ctypes
import importlib.util
import math
import os
import platform
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

if os.name == "nt":
    # Windows uses the copy of Microsoft's C++ runtime that is loaded first. llama.cpp needs 14.40 or newer and crashes with
    # the older one that many computers have, so load the new one that comes with scikit-learn before anything else.
    for dll in ("vcomp140.dll", "msvcp140.dll"):
        try:
            ctypes.WinDLL(str(Path(importlib.util.find_spec("sklearn").origin).parent / ".libs" / dll))
        except (AttributeError, OSError) as e:
            print(f"{dll} of scikit-learn was not loaded: {e}", file=sys.stderr, flush=True)

import numpy as np
import torch

from sampling import next_token
from t3_backends import LlamaBackend, TorchBackend
from worker_sdk import Ahead, Cancelled, serve, write_wav

MAX_SPEECH_TOKENS = 1000  # upstream limit: 40 s at 25 tokens/s
QUIET_TOKEN = 4299        # upstream's "quiet" token, put between sentences that are rendered together
SAMPLES_PER_TOKEN = 960
JOINT_TOKENS = 450        # longest stretch of new speech rendered in one go


def expected_tokens(text):
    return int(len(text) * 1.8) + 10


def llama_runs_here():
    """The llama.cpp build uses AVX2. Without it (older and some low-cost processors) the program would be stopped at once."""
    return platform.machine().lower() not in ("amd64", "x86_64") or torch.backends.cpu.get_cpu_capability().startswith("AVX")


def solve(estimator, rate, progress):
    """Upstream's Euler solver without guidance in the first step.

    Guidance doubles the work of a step. In the very first step, from pure noise, it points away from the exact
    solution: 4 steps come closer to it without that one. Dropping it in later steps too lowered voice similarity.
    """
    def run(x, t_span, mu, mask, spks, cond, meanflow=False):
        zero = [torch.zeros_like(v) for v in (mu, spks, cond)]
        steps = len(t_span) - 1
        for i in range(steps):
            progress(i, steps)
            t = t_span[i:i + 1]
            if i:
                mu2, spks2, cond2 = (torch.cat([a, b]) for a, b in zip((mu, spks, cond), zero))
                a, b = estimator(torch.cat([x, x]), torch.cat([mask, mask]), mu2, t.expand(2), spks2, cond2).chunk(2)
                v = (1 + rate) * a - rate * b
            else:
                v = estimator(x, mask, mu, t, spks, cond)
            x = x + (t_span[i + 1] - t_span[i]) * v
        return x
    return run


class ChatterboxEngine:
    def __init__(self):
        self.model = None
        self.cond_cache = {}
        self.ahead = Ahead()

    def load(self, p, job):
        self.params, self.card_problem = p, None
        if p.get("device", "auto") != "cpu":
            if torch.cuda.is_available():
                try:
                    out = self._load(p, "cuda", job)
                    self._warm_up()
                    return out
                except (RuntimeError, AssertionError, NotImplementedError) as e:
                    self._leave_card(e)
            else:
                self.card_problem = "PyTorch cannot use it; a newer NVIDIA driver may help" if torch.version.cuda else "support for it is not installed"
        return self._load(p, "cpu", job)

    def _leave_card(self, why):
        print(f"The graphics card could not be used, continuing on the processor: {why}", file=sys.stderr, flush=True)
        self.card_problem = (str(why) or type(why).__name__).splitlines()[0][:200]
        self.model = self.backend = None
        self.cond_cache.clear()
        try:
            torch.cuda.empty_cache()
        except RuntimeError:  # a card that stopped working fails here too
            pass

    def _warm_up(self):
        """A short run of both models, so a card that cannot do the work is found while loading."""
        dim = self.model.t3.dim
        self.backend.start([np.zeros((2, 8, dim), dtype=np.float32)], 2)
        self.backend.step([0], np.zeros((1, dim), dtype=np.float32))
        self._estimator_pass(64)

    @torch.inference_mode()
    def _estimator_pass(self, frames):
        estimator = self.model.s3gen.flow.decoder.estimator
        f = lambda *s: torch.zeros(*s, device=next(estimator.parameters()).device)
        estimator(f(2, 80, frames), f(2, 1, frames) + 1, f(2, 80, frames), f(2), f(2, 80), f(2, 80, frames)).sum().item()

    def _text_model(self, state):
        """The T3 network with these weights, on the processor. They stay memory-mapped, so no second copy is made."""
        from transformers.models.llama.modeling_llama import LlamaRotaryEmbedding
        from src.chatterbox_.models.t3 import T3
        from src.chatterbox_.models.t3.modules.t3_config import T3Config

        hp = T3Config.english_only()
        hp.text_tokens_dict_size = state["text_emb.weight"].shape[0]
        with torch.device("meta"):
            t3 = T3(hp=hp)
        t3.load_state_dict(state, strict=True, assign=True)
        # Rotary tables are computed, not stored in the checkpoint; one shared copy serves every layer.
        rotary = LlamaRotaryEmbedding(config=t3.cfg)
        t3.tfmr.rotary_emb = rotary
        for layer in t3.tfmr.layers:
            if hasattr(layer.self_attn, "rotary_emb"):
                layer.self_attn.rotary_emb = rotary
        leftover = [n for n, b in t3.named_buffers() if b.is_meta]
        if leftover:
            raise RuntimeError(f"uninitialised buffers: {leftover}")
        return t3.eval()

    def _torch_text(self, t3):
        return TorchBackend(t3 if self.device == "cpu" else self._text_model(t3.state_dict()).to(self.device), self.device)

    def _load(self, p, device, job):
        code, base, t3_path = Path(p["code_dir"]), Path(p["base_dir"]), Path(p["t3_path"])
        job.progress("starting the voice engine")
        sys.path.insert(0, str(code))
        from safetensors.torch import load_file
        from src.chatterbox_.models.s3gen import S3Gen
        from src.chatterbox_.models.tokenizers import EnTokenizer
        from src.chatterbox_.models.voice_encoder import VoiceEncoder
        from src.chatterbox_.tts import ChatterboxTTS

        threads = max(1, (os.cpu_count() or 2) // 2)
        torch.set_num_threads(int(p.get("audio_threads") or threads))
        self.device = device

        job.progress("loading text model")
        state = load_file(str(t3_path))
        if any(k.startswith("t3.") for k in state):
            state = {k[3:]: v for k, v in state.items() if k.startswith("t3.")}
        t3 = self._text_model(state)  # its small first layers always run on the processor
        self.backend = None
        if p.get("gguf_path") and llama_runs_here() and (device == "cpu" or p.get("text_on") != "card"):
            # The PyTorch transformer weights stay memory-mapped and untouched, so they cost no RAM.
            try:
                self.backend = LlamaBackend(p["gguf_path"], int(p.get("text_threads") or threads))
            except (ImportError, OSError, RuntimeError) as e:
                # Same results, only slower. Seen when the llama.cpp library cannot load on this system.
                print(f"llama.cpp is not available ({e}); using PyTorch for the text model", file=sys.stderr, flush=True)
        self.backend = self.backend or self._torch_text(t3)
        self.speech_emb = t3.speech_emb.weight.detach().float().numpy()
        self.speech_pos = t3.speech_pos_emb.emb.weight.detach().float().numpy()

        job.progress("loading voice decoder")
        s3gen = S3Gen()
        missing, unexpected = s3gen.load_state_dict(load_file(str(base / "s3gen.safetensors")), strict=False, assign=True)
        bad = [k for k in missing if k not in S3Gen.ignore_state_dict_missing]
        if bad or unexpected:
            raise RuntimeError(f"s3gen checkpoint mismatch: missing={bad[:3]} unexpected={unexpected[:3]}")
        s3gen.to(self.device).eval()
        ve = VoiceEncoder()
        ve.load_state_dict(load_file(str(base / "ve.safetensors")))
        ve.to(self.device).eval()

        tok = EnTokenizer(p.get("tokenizer") or str(base / "tokenizer.json"))
        self.model = ChatterboxTTS(t3, s3gen, ve, tok, self.device)
        self.prefix = p.get("text_prefix", "")
        self.cond_cache.clear()
        return {"device": self.device, "backend": self.backend.name, "sample_rate": self.model.sr, "vocab": t3.hp.text_tokens_dict_size, "card_problem": self.card_problem}

    def _conditionals(self, refs, exaggeration):
        key = tuple((r, os.stat(r).st_mtime_ns) for r in refs)
        if key not in self.cond_cache:
            m = self.model
            m.prepare_conditionals(refs[0], exaggeration=exaggeration)
            conds = m.conds
            conds.t3 = conds.t3.to(device="cpu")  # the part for the text model
            if len(refs) > 1:
                # Upstream averages utterance embeddings inside VoiceEncoder; extra clips
                # extend that average. Prompt tokens and mel still come from clip 1.
                import librosa
                wavs = [librosa.load(r, sr=16000)[0] for r in refs]
                emb = torch.from_numpy(m.ve.embeds_from_wavs(wavs, sample_rate=16000)).float().mean(0, keepdim=True)
                conds.t3.speaker_emb = emb / emb.norm(dim=-1, keepdim=True)
            if len(self.cond_cache) >= 8:
                self.cond_cache.pop(next(iter(self.cond_cache)))
            self.cond_cache[key] = conds
        conds = self.cond_cache[key]
        conds.t3.emotion_adv = exaggeration * torch.ones(1, 1, 1)
        return conds

    def _prompt(self, cond, text):
        """Input embeddings for one sentence, and how many of its characters the model does not know."""
        t3, hp = self.model.t3, self.model.t3.hp
        ids = self.model.tokenizer.text_to_tokens(text)
        unknown = int((ids == self.model.tokenizer.tokenizer.token_to_id("[UNK]")).sum())
        ids = torch.nn.functional.pad(ids, (1, 1), value=0)
        ids[:, 0], ids[:, -1] = hp.start_text_token, hp.stop_text_token
        bos = torch.full((2, 1), hp.start_speech_token, dtype=torch.long)
        with torch.inference_mode():
            # cfg_weight only switches the second row to "without text" here.
            emb, _ = t3.prepare_input_embeds(t3_cond=cond, text_tokens=ids.long().expand(2, -1), speech_tokens=bos, cfg_weight=1.0)
        first = self.speech_emb[hp.start_speech_token] + self.speech_pos[0]
        return np.concatenate([emb.float().numpy(), np.broadcast_to(first, (2, 1, len(first)))], axis=1), unknown

    def _speech_tokens(self, prompts, texts, seeds, g, progress):
        """Speak all sentences in step, each with its own random numbers."""
        hp, n = self.model.t3.hp, len(prompts)
        expect = [expected_tokens(t) for t in texts]
        limit = [min(MAX_SPEECH_TOKENS, 2 * e + 60) for e in expect]
        rngs = [np.random.default_rng(s) for s in seeds]
        ids, finished, live = [[hp.start_speech_token] for _ in range(n)], [False] * n, list(range(n))
        opts = {k: float(g[k]) for k in ("cfg_weight", "repetition_penalty", "temperature", "min_p")}
        logits = self.backend.start(prompts, max(limit))
        while True:
            still = []
            for row, i in enumerate(live):
                t = next_token(logits[row], set(ids[i]), rngs[i], **opts)
                ids[i].append(t)
                if t == hp.stop_speech_token:
                    finished[i] = True
                elif len(ids[i]) <= limit[i]:
                    still.append(i)
            live = still
            if not live:
                break
            step = len(ids[live[0]]) - 1
            if step % 5 == 0:
                progress(min(0.98, sum(min(len(x), e) if i in live else e for i, (x, e) in enumerate(zip(ids, expect))) / sum(expect)))
            logits = self.backend.step(live, np.stack([self.speech_emb[ids[i][-1]] + self.speech_pos[step] for i in live]))
        return [[t for t in x[1:] if t < 6561] for x in ids], finished

    @torch.inference_mode()
    def _render(self, tokens, gen, g, seed, progress):
        """Speech tokens of one or more sentences -> one waveform each."""
        keep = int(float(g["prompt_seconds"]) * 25)
        ref = {**gen, "prompt_token": gen["prompt_token"][:, -keep:], "prompt_feat": gen["prompt_feat"][:, -2 * keep:]}
        ref["prompt_token_len"] = torch.tensor([ref["prompt_token"].shape[1]], device=self.device)
        s3, gap, seq, spans = self.model.s3gen, 4, [], []
        for x in tokens:
            seq += [QUIET_TOKEN] * gap if seq else []
            spans.append((len(seq), len(seq) + len(x)))
            seq += x
        cfm = s3.flow.decoder
        cfm.solve_euler = solve(cfm.estimator, cfm.inference_cfg_rate, progress)
        torch.manual_seed(seed)
        wav, _ = s3.inference(speech_tokens=torch.tensor([seq], device=self.device), ref_dict=ref, n_cfm_timesteps=int(g["cfm_steps"]))
        wav = wav.squeeze(0).float().cpu().numpy()
        out, ramp = [], np.linspace(0, 1, 240, dtype=np.float32)
        for k, (a, b) in enumerate(spans):  # cut in the middle of the quiet gaps
            w = wav[max(0, a - gap // 2) * SAMPLES_PER_TOKEN if k else 0:(b + gap // 2) * SAMPLES_PER_TOKEN].copy()
            if k:
                w[:240] *= ramp
            if k < len(spans) - 1:
                w[-240:] *= ramp[::-1]
            out.append(w)
        return out

    def synthesize(self, req, job):
        if self.model is None:
            raise RuntimeError("model is not loaded")
        run = self._tune if req.get("task") == "tune" else self._synthesize
        try:
            return run(req, job)
        except BaseException as e:
            self.ahead.stop()
            if self.device == "cpu" or not isinstance(e, RuntimeError):
                raise
            self._leave_card(e)
        self._load(self.params, "cpu", job)
        return run(req, job)

    def _speak(self, voice, items, g, progress):
        """The text model's half of the work: speech tokens, whether each sentence was finished, and its number of unknown characters."""
        from src.chatterbox_.tts import punc_norm
        texts = [punc_norm(self.prefix + i["text"].strip()) for i in items]
        prompts, unknown = zip(*(self._prompt(voice, t) for t in texts))
        return *self._speech_tokens(prompts, texts, [int(i.get("seed") or 0) for i in items], g, progress), unknown

    def _synthesize(self, req, job):
        g = {"temperature": 0.5, "repetition_penalty": 1.5, "min_p": 0.05, "cfg_weight": 0.5, "exaggeration": 0.5,
             "cfm_steps": 10, "prompt_seconds": 10, "joint": 0, **(req.get("params") or {})}
        items = req.get("items") or [req]
        seeds = [int(i.get("seed") or 0) for i in items]
        torch.manual_seed(seeds[0])
        np.random.seed(seeds[0] % 2**32)
        job.progress("reading reference voice")
        conds = self._conditionals(req["references"], float(g["exaggeration"]))

        def text_work(items):
            return [req["references"], g, [[i["text"], i.get("seed")] for i in items]], lambda progress: self._speak(conds.t3, items, g, progress)

        began = time.perf_counter()
        # Reported as one fraction of the whole call: the text model is the first half, the decoder the second.
        tokens, finished, unknown = self.ahead.do(*text_work(items), lambda f: job.progress("speaking", round(f / 2, 3), 1), job.check)
        spoken = time.perf_counter()
        if any(len(t) < 3 for t in tokens):
            raise ValueError("the model stopped before producing speech; try another seed")
        if req.get("next") and self.device != "cpu" and self.backend.name == "llama.cpp":
            self.ahead.start(*text_work(req["next"]))
        groups = [[0]]
        for i in range(1, len(tokens)):
            if g["joint"] and sum(len(tokens[k]) for k in groups[-1]) + len(tokens[i]) <= JOINT_TOKENS:
                groups[-1].append(i)
            else:
                groups.append([i])
        out = []
        for n, group in enumerate(groups):
            wavs = self._render([tokens[i] for i in group], conds.gen, g, seeds[group[0]],
                                lambda k, steps: job.progress("rendering audio", round(0.5 + (n + k / (steps + 1)) / len(groups) / 2, 3), 1))
            for i, wav in zip(group, wavs):
                job.check()
                # Resemble's imperceptible Perth watermark is always applied, as upstream does.
                wav = self.model.watermarker.apply_watermark(wav, sample_rate=self.model.sr)
                out.append({**write_wav(items[i]["out_path"], wav, self.model.sr), "truncated": not finished[i],
                            "unknown_tokens": unknown[i], "speech_tokens": len(tokens[i]), "watermark": "perth"})
        print(f"{len(items)} sentences, {sum(o['duration_s'] for o in out):.1f} s of speech: {spoken - began:.1f} s for the text, {time.perf_counter() - spoken:.1f} s for the sound", file=sys.stderr, flush=True)
        return {"items": out, "device": self.device} if req.get("items") else out[0]

    def _tune(self, req, job):
        """Time a few steps of both models in every way this computer offers and keep the fastest. Takes about 15 seconds, once per computer."""
        logical = os.cpu_count() or 2
        cores = max(1, min(int(req.get("cores") or logical), logical))
        fast = logical - cores  # on processors with fast and slow cores, only the fast ones run two threads each
        choices = sorted({cores, logical, *([cores // 2] if cores > 4 else []), *([fast, 2 * fast] if 0 < fast < cores else [])})
        card, decoder, dim = self.device != "cpu", self.model.s3gen.flow.decoder.estimator, self.model.t3.dim
        if card:  # feeding the card keeps one thread busy, and the text model's threads wait for the slowest of them
            choices = [t for t in choices if t < logical] or [max(1, logical - 1)]

        def decode_time():
            job.progress("measuring this computer")
            at = time.perf_counter()
            self._estimator_pass(300)
            return time.perf_counter() - at

        def step_time(backend, n):
            job.progress("measuring this computer")
            backend.start([np.zeros((2, 16, dim), dtype=np.float32)] * n, 16)
            took = []
            for _ in range(12):
                at = time.perf_counter()
                backend.step(list(range(n)), np.zeros((n, dim), dtype=np.float32))
                took.append(time.perf_counter() - at)
            return sorted(took)[4]

        if card:
            decode_time()  # the first run also loads the card's programs
            until, on_card = time.perf_counter() + 1.5, math.inf  # an idle card takes a moment to reach its full speed
            while time.perf_counter() < until:
                on_card = min(on_card, decode_time())
            decoder.to("cpu")
        self._estimator_pass(150)
        audio = dict.fromkeys(choices, math.inf)
        for _ in range(2):  # twice round, so a processor that warms up does not favour the first one tried
            for t in choices:
                torch.set_num_threads(t)
                audio[t] = min(audio[t], decode_time())
        best = min(audio, key=audio.get)
        torch.set_num_threads(best)
        out = {"device": "cpu", "text_on": "cpu", "audio_threads": best, "decoder_ms": round(audio[best] * 1000), "batch": 1, "card_problem": self.card_problem}

        llama, text = self.backend if self.backend.name == "llama.cpp" else None, math.inf
        if llama:
            def with_threads(t, n):
                if t != llama.threads:
                    llama.use_threads(t)
                return step_time(llama, n)

            two = {t: with_threads(t, 2) for t in choices}
            out["text_threads"] = min(two, key=two.get)
            roomy = int(req.get("memory_mb") or 0) > 24_000
            per = {n: with_threads(out["text_threads"], n) / n for n in ((1, 2, 3, 4, 6, 8) if roomy else (1, 2, 3, 4))}
            for n in per:  # each larger batch needs more memory and delays the first sound, so it must be clearly faster
                if per[n] < 0.93 * per[out["batch"]]:
                    out["batch"] = n
            text = per[out["batch"]]
            out["step_ms"] = {n: round(v * n * 1000, 1) for n, v in per.items()}
        if not card:
            return out

        # Seconds of work per second of speech. A real Balanced run took as long as about 35 of these text steps and 3 of these decoder
        # passes. The processor speaks the next sentences while the card renders the current ones, so there only the longer one counts.
        decoder.to(self.device)
        plans = {"cpu": 35 * text + 3 * audio[best], "both": max(35 * text, 3 * on_card)}
        if not llama:
            plans = {"card": 0.0}  # it is there already, and PyTorch's text model is far slower on a processor
        elif torch.cuda.get_device_properties(0).total_memory > 5.5e9:  # both models and their working memory
            try:
                self.backend = self._torch_text(self.model.t3)
                plans["card"] = 35 * min(step_time(self.backend, 4) for _ in range(2)) / 4 + 3 * on_card
            except RuntimeError as e:
                print(f"The text model does not run on the graphics card: {e}", file=sys.stderr, flush=True)
            if min(plans, key=plans.get) != "card":
                self.backend = llama
                torch.cuda.empty_cache()
        plan = min(plans, key=plans.get)
        print(f"Measured: {out} card decoder {on_card * 1000:.0f} ms, plans {plans}", file=sys.stderr, flush=True)
        if plan == "cpu":
            self.params = {**self.params, "device": "cpu", "text_threads": out["text_threads"], "audio_threads": best}
            self._load(self.params, "cpu", job)
            return out
        return {**out, "device": self.device, "decoder_ms": round(on_card * 1000), **({"text_on": "card", "batch": 4} if plan == "card" else {})}


if __name__ == "__main__":
    serve(ChatterboxEngine())
