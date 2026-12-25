"""Chatterbox-family engine (BanglaBox, Bangladeshi 888k fine-tune). Runs in envs/chatterbox.

Uses the upstream model code unchanged except for the T3 token loop, which adds progress,
cancellation and seeding. When a GGUF file is configured, the T3 transformer runs in llama.cpp:
the F16 file reproduces the PyTorch fp32 logits (see BENCHMARK_REPORT.md) and is far faster on a
CPU. Sampling maths is upstream's in both cases.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import numpy as np
import torch

from worker_sdk import serve, write_wav

MAX_SPEECH_TOKENS = 1000  # upstream limit: 40 s at 25 tokens/s


class ChatterboxEngine:
    def __init__(self):
        self.model = None
        self.cond_cache = {}

    def load(self, p, job):
        code, base, t3_path = Path(p["code_dir"]), Path(p["base_dir"]), Path(p["t3_path"])
        sys.path.insert(0, str(code))
        from safetensors.torch import load_file
        from transformers.models.llama.modeling_llama import LlamaRotaryEmbedding
        from src.chatterbox_.models.s3gen import S3Gen
        from src.chatterbox_.models.t3 import T3
        from src.chatterbox_.models.t3.modules.t3_config import T3Config
        from src.chatterbox_.models.tokenizers import EnTokenizer
        from src.chatterbox_.models.voice_encoder import VoiceEncoder
        from src.chatterbox_.tts import ChatterboxTTS

        torch.set_num_threads(int(p.get("threads") or max(1, (os.cpu_count() or 2) // 2)))
        self.device = "cuda" if torch.cuda.is_available() else "cpu"

        job.progress("loading text model")
        state = load_file(str(t3_path))
        if any(k.startswith("t3.") for k in state):
            state = {k[3:]: v for k, v in state.items() if k.startswith("t3.")}
        hp = T3Config.english_only()
        hp.text_tokens_dict_size = state["text_emb.weight"].shape[0]
        with torch.device("meta"):
            t3 = T3(hp=hp)
        # assign=True keeps the weights memory-mapped, so no second copy is made.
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
        t3.to(self.device).eval()
        self.threads = torch.get_num_threads()
        self.llama = None
        if p.get("gguf_path") and self.device == "cpu":
            # The PyTorch transformer weights stay memory-mapped and untouched, so they cost no RAM.
            try:
                from t3_llama import T3Llama
                self.llama = T3Llama(p["gguf_path"], self.threads)
            except (ImportError, OSError) as e:
                # Same results, only slower. Seen when the llama.cpp library cannot load on this system.
                print(f"llama.cpp is not available ({e}); using PyTorch for the text model", file=sys.stderr, flush=True)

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
        return {"device": self.device, "backend": "llama.cpp" if self.llama else "pytorch", "sample_rate": self.model.sr, "vocab": hp.text_tokens_dict_size}

    def _conditionals(self, refs, exaggeration):
        key = tuple((r, os.stat(r).st_mtime_ns) for r in refs)
        if key not in self.cond_cache:
            m = self.model
            m.prepare_conditionals(refs[0], exaggeration=exaggeration)
            conds = m.conds
            if len(refs) > 1:
                # Upstream averages utterance embeddings inside VoiceEncoder; extra clips
                # extend that average. Prompt tokens and mel still come from clip 1.
                import librosa
                wavs = [librosa.load(r, sr=16000)[0] for r in refs]
                emb = torch.from_numpy(m.ve.embeds_from_wavs(wavs, sample_rate=16000)).float().mean(0, keepdim=True)
                conds.t3.speaker_emb = (emb / emb.norm(dim=-1, keepdim=True)).to(self.device)
            if len(self.cond_cache) >= 8:
                self.cond_cache.pop(next(iter(self.cond_cache)))
            self.cond_cache[key] = conds
        conds = self.cond_cache[key]
        conds.t3.emotion_adv = exaggeration * torch.ones(1, 1, 1, device=self.device)
        return conds

    @torch.inference_mode()
    def _speech_tokens(self, cond, text_ids, g, job, estimate):
        from transformers.generation.logits_process import MinPLogitsWarper, RepetitionPenaltyLogitsProcessor, TopPLogitsWarper

        t3, hp = self.model.t3, self.model.t3.hp
        bos = torch.full((1, 1), hp.start_speech_token, dtype=torch.long, device=self.device)
        embeds, _ = t3.prepare_input_embeds(t3_cond=cond, text_tokens=text_ids,
                                            speech_tokens=bos.expand(2, 1), cfg_weight=g["cfg_weight"])
        bos_emb = t3.speech_emb(bos) + t3.speech_pos_emb.get_fixed_embedding(0)
        step_in = torch.cat([embeds, bos_emb.expand(2, -1, -1)], dim=1)
        rep = RepetitionPenaltyLogitsProcessor(penalty=float(g["repetition_penalty"]))
        min_p, top_p = MinPLogitsWarper(min_p=g["min_p"]), TopPLogitsWarper(top_p=g["top_p"])
        ids, past, finished = bos, None, False
        if self.llama:
            self.llama.reset()
        for i in range(MAX_SPEECH_TOKENS):
            if self.llama:
                logits = torch.from_numpy(self.llama.feed(step_in.numpy()))
            else:
                out = t3.tfmr(inputs_embeds=step_in, past_key_values=past, use_cache=True)
                past = out.past_key_values
                logits = t3.speech_head(out.last_hidden_state[:, -1, :])
            cond_l, uncond_l = logits[0:1], logits[1:2]
            logits = cond_l + g["cfg_weight"] * (cond_l - uncond_l)
            logits = rep(ids, logits) / g["temperature"]
            logits = top_p(ids, min_p(ids, logits))
            nxt = torch.multinomial(torch.softmax(logits, dim=-1), 1)
            ids = torch.cat([ids, nxt], dim=1)
            if nxt.item() == hp.stop_speech_token:
                finished = True
                break
            if i % 5 == 0:
                job.progress("speaking", i, max(estimate, i + 1))
            step_in = (t3.speech_emb(nxt) + t3.speech_pos_emb.get_fixed_embedding(i + 1)).expand(2, -1, -1)
        toks = ids[0, 1:]
        return toks[toks < 6561], finished

    def synthesize(self, req, job):
        if self.model is None:
            raise RuntimeError("model is not loaded")
        from src.chatterbox_.tts import punc_norm

        g = {"temperature": 0.5, "repetition_penalty": 1.5, "min_p": 0.05, "top_p": 1.0,
             "cfg_weight": 0.5, "exaggeration": 0.5, "cfm_steps": 10, **(req.get("params") or {})}
        seed = int(req.get("seed") or 0)
        torch.manual_seed(seed)
        np.random.seed(seed % 2**32)

        job.progress("reading reference voice")
        conds = self._conditionals(req["references"], float(g["exaggeration"]))
        text = punc_norm(self.prefix + req["text"].strip())
        ids = self.model.tokenizer.text_to_tokens(text)
        unk = self.model.tokenizer.tokenizer.token_to_id("[UNK]")
        unknown = int((ids == unk).sum())
        hp = self.model.t3.hp
        ids = torch.nn.functional.pad(ids, (1, 1), value=0)
        ids[:, 0], ids[:, -1] = hp.start_text_token, hp.stop_text_token
        ids = ids.to(self.device).long().expand(2, -1)

        tokens, finished = self._speech_tokens(conds.t3, ids, g, job, estimate=int(len(text) * 1.8))
        if tokens.numel() < 3:
            raise RuntimeError("the model stopped before producing speech; try another seed")
        job.progress("rendering audio")
        with torch.inference_mode():
            wav, _ = self.model.s3gen.inference(speech_tokens=tokens, ref_dict=conds.gen, n_cfm_timesteps=int(g["cfm_steps"]))
        job.check()
        # Resemble's imperceptible Perth watermark is always applied, as upstream does.
        wav = self.model.watermarker.apply_watermark(wav.squeeze(0).cpu().numpy(), sample_rate=self.model.sr)
        return {**write_wav(req["out_path"], wav, self.model.sr), "truncated": not finished,
                "unknown_tokens": unknown, "speech_tokens": int(tokens.numel()), "watermark": "perth"}


if __name__ == "__main__":
    serve(ChatterboxEngine())
