"""Local analysis engine: Bengali transcription and speaker similarity. Runs in envs/analysis.

ops (through "synthesize" with a "task" field): transcribe, similarity, speakers.
"""
import os

os.environ.setdefault("HF_HUB_OFFLINE", "1")
import numpy as np
import torch

from worker_sdk import serve


def _load16k(path):
    import soundfile as sf
    import torchaudio
    x, sr = sf.read(path, dtype="float32", always_2d=True)
    x = torch.from_numpy(x.mean(1))
    return torchaudio.functional.resample(x, sr, 16000) if sr != 16000 else x


class AnalysisEngine:
    asr = spk = None

    def load(self, p, job):
        self.p = p
        torch.set_num_threads(int(p.get("threads") or max(1, (os.cpu_count() or 2) // 2)))
        return {"device": "cpu"}

    def _asr(self):
        if self.asr is None:
            from faster_whisper import WhisperModel
            self.asr = WhisperModel(self.p["asr_dir"], device="cpu", compute_type="int8", cpu_threads=torch.get_num_threads())
        return self.asr

    def _spk(self):
        if self.spk is None:
            from speechbrain.inference.speaker import EncoderClassifier
            d = self.p["ecapa_dir"]
            from speechbrain.utils.fetching import LocalStrategy
            # NO_LINK: use the files where they are. The default makes symbolic links, which Windows refuses without admin rights.
            self.spk = EncoderClassifier.from_hparams(source=d, savedir=d, overrides={"pretrained_path": d}, run_opts={"device": "cpu"},
                                                      local_strategy=LocalStrategy.NO_LINK)
        return self.spk

    def _embed(self, x):
        with torch.inference_mode():
            e = self._spk().encode_batch(x[None])[0, 0]
        return e / e.norm()

    def synthesize(self, req, job):
        return getattr(self, "do_" + req["task"])(req, job)

    def do_transcribe(self, req, job):
        job.progress("transcribing")
        # This fine-tune was trained without timestamps. Asking for them, or starting exactly on
        # speech, makes it drop the first word, so decode without them after a short lead-in.
        x = np.concatenate([np.zeros(4800, dtype=np.float32), _load16k(req["path"]).numpy()])
        segs, info = self._asr().transcribe(x, language="bn", beam_size=5, vad_filter=False, without_timestamps=True,
                                            condition_on_previous_text=False, temperature=0.0)
        out = []
        for s in segs:
            job.progress("transcribing", round(s.end, 1), round(info.duration, 1))
            out.append(s.text.strip())
        return {"text": " ".join(out).strip()}

    def do_similarity(self, req, job):
        """Cosine similarity of ECAPA-TDNN embeddings between a reference and each file."""
        ref = self._embed(_load16k(req["reference"]))
        out = []
        for i, f in enumerate(req["paths"]):
            job.progress("comparing voices", i, len(req["paths"]))
            out.append(round(float(ref @ self._embed(_load16k(f))), 4))
        return {"similarity": out}

    def do_speakers(self, req, job):
        """Lowest similarity between 2.5 s windows: a low value suggests more than one speaker."""
        x = _load16k(req["path"])
        n = 40000
        if len(x) < 2 * n:
            return {"min_window_similarity": None}
        win = [x[i:i + n] for i in range(0, len(x) - n + 1, n)]
        e = torch.stack([self._embed(w) for w in win])
        s = (e @ e.T).numpy()
        return {"min_window_similarity": round(float(s[np.triu_indices(len(win), 1)].min()), 3)}


if __name__ == "__main__":
    serve(AnalysisEngine())
