"""OmniVoice engine (k2-fsa, 600+ languages, non-commercial weights). Runs in envs/omnivoice."""
import os

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import torch

from worker_sdk import serve, write_wav


class OmniVoiceEngine:
    model = None

    def load(self, p, job):
        from omnivoice import OmniVoice
        torch.set_num_threads(int(p.get("threads") or max(1, (os.cpu_count() or 2) // 2)))
        cuda = torch.cuda.is_available()
        job.progress("loading model")
        self.model = OmniVoice.from_pretrained(p["model_dir"], device_map="cuda:0" if cuda else "cpu",
                                               dtype=torch.float16 if cuda else torch.float32).eval()
        self.prompts = {}
        self.hook = None
        return {"device": "cuda" if cuda else "cpu", "backend": "pytorch", "sample_rate": int(self.model.sampling_rate)}

    def synthesize(self, req, job):
        if self.model is None:
            raise RuntimeError("model is not loaded")
        ref, ref_text = req["references"][0], (req.get("reference_text") or "").strip()
        if not ref_text:
            raise ValueError("OmniVoice needs the exact transcript of the reference recording.")
        g = {"num_step": 32, "guidance_scale": 2.0, "speed": 1.0, **(req.get("params") or {})}
        torch.manual_seed(int(req.get("seed") or 0))
        job.progress("reading reference voice")
        key = (ref, os.stat(ref).st_mtime_ns, ref_text)
        if key not in self.prompts:
            self.prompts = {key: self.model.create_voice_clone_prompt(ref, ref_text)}
        steps, done = int(g["num_step"]), [0]

        def tick(*_):
            job.progress("speaking", done[0], steps)
            done[0] += 1

        hook = self.model.register_forward_pre_hook(tick)
        try:
            with torch.inference_mode():
                wav = self.model.generate(text=req["text"], language="bn", voice_clone_prompt=self.prompts[key],
                                          num_step=steps, guidance_scale=float(g["guidance_scale"]), speed=float(g["speed"]))[0]
        finally:
            hook.remove()
        return {**write_wav(req["out_path"], wav, int(self.model.sampling_rate)), "watermark": None}


if __name__ == "__main__":
    serve(OmniVoiceEngine())
