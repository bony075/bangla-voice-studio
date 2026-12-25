"""Runs the T3 backbone through llama.cpp with two parallel sequences (conditioned + unconditioned) for guidance."""
import ctypes

import llama_cpp as L
import numpy as np


class T3Llama:
    def __init__(self, path, threads, n_ctx=2400, batch=512):
        L.llama_backend_init()
        mp = L.llama_model_default_params()
        mp.n_gpu_layers = 0
        self.model = L.llama_model_load_from_file(path.encode(), mp)
        if not self.model:
            raise RuntimeError(f"could not load {path}")
        cp = L.llama_context_default_params()
        # Both sequences get n_ctx/2 positions: prompt (< 200 + text) plus 1000 speech tokens.
        cp.n_ctx, cp.n_batch, cp.n_ubatch, cp.n_seq_max = n_ctx, batch, batch, 2
        cp.n_threads = cp.n_threads_batch = threads
        self.ctx = L.llama_init_from_model(self.model, cp)
        if not self.ctx:
            raise MemoryError("could not create the llama.cpp context")
        self.dim = L.llama_model_n_embd(self.model)
        self.vocab = L.llama_vocab_n_tokens(L.llama_model_get_vocab(self.model))
        self.size, self.per_seq = batch, n_ctx // 2
        self.batch = L.llama_batch_init(batch, self.dim, 1)
        self.pos = 0

    def reset(self):
        L.llama_memory_clear(L.llama_get_memory(self.ctx), True)
        self.pos = 0

    def feed(self, emb, all_logits=False):
        """emb: float32 [2, T, dim]. Returns logits [2, vocab] for the last step (or [2, T, vocab])."""
        emb = np.ascontiguousarray(emb, dtype=np.float32)
        steps = emb.shape[1]
        if self.pos + steps > self.per_seq:
            raise RuntimeError("the text is too long for one pass; use shorter chunks")
        kept, done, b = [], 0, self.batch
        while done < steps:
            n = min(self.size // 2, steps - done)
            part = emb[:, done:done + n].reshape(-1, self.dim)
            ctypes.memmove(b.embd, part.tobytes(), part.nbytes)
            b.n_tokens, want = 2 * n, []
            for s in range(2):
                for t in range(n):
                    i = s * n + t
                    b.pos[i], b.n_seq_id[i], b.seq_id[i][0] = self.pos + t, 1, s
                    last = done + t == steps - 1
                    b.logits[i] = int(all_logits or last)
                    if b.logits[i]:
                        want.append(i)
            if rc := L.llama_decode(self.ctx, b):
                raise RuntimeError(f"llama.cpp decode failed ({rc})")
            for i in want:
                kept.append(np.ctypeslib.as_array(L.llama_get_logits_ith(self.ctx, i), (self.vocab,)).copy())
            if all_logits and done + n < steps:
                kept.append(None)  # marks a batch boundary
            self.pos += n
            done += n
        if not all_logits:
            return np.stack(kept)
        groups, cur = [], []
        for k in kept + [None]:
            if k is None:
                groups.append(np.stack(cur).reshape(2, -1, self.vocab))
                cur = []
            else:
                cur.append(k)
        return np.concatenate(groups, axis=1)

    def close(self):
        if self.ctx:
            L.llama_batch_free(self.batch)
            L.llama_free(self.ctx)
            L.llama_model_free(self.model)
            self.ctx = None
