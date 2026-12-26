"""Runs the T3 transformer for several sentences at once.

Every sentence needs two sequences (with and without the text, for guidance). One step for three
sentences costs only a little more than one step for one, because most of the time goes into reading
the weights from memory. Both classes share one interface:

    start([emb, ...], room) emb: float32 [2, T, dim] per sentence -> logits [n, 2, vocab]
    step([slot, ...], emb)  emb: float32 [n, dim], the same input for both sequences -> logits [n, 2, vocab]

`room` is how many steps may follow.
"""
import ctypes
import logging

import numpy as np


class LlamaBackend:
    """llama.cpp on the processor."""
    name = "llama.cpp"

    def __init__(self, path, threads):
        import llama_cpp as L
        self.L, self.threads, self.ctx, self.shape = L, threads, None, (0, 0)
        self.known = []  # [(embeddings, saved state)], newest last: prompt beginnings that need not be read again
        logging.getLogger("llama-cpp-python").setLevel(logging.WARNING)  # its thousands of debug lines would bury real problems in the log
        L.llama_backend_init()
        mp = L.llama_model_default_params()
        mp.n_gpu_layers = 0
        self.model = L.llama_model_load_from_file(path.encode(), mp)
        if not self.model:
            raise RuntimeError(f"could not load {path}")
        self.dim = L.llama_model_n_embd(self.model)
        self.vocab = L.llama_vocab_n_tokens(L.llama_model_get_vocab(self.model))
        self.size = 512
        self.batch = L.llama_batch_init(self.size, self.dim, 1)

    def _context(self, n, length):
        """Memory is reserved for what this batch can need, about 0.25 MB per position and sentence."""
        length = -(-length // 128) * 128
        if self.ctx and self.shape[0] >= n and self.shape[1] >= length:
            self.L.llama_memory_clear(self.L.llama_get_memory(self.ctx), True)
            return
        self._free()
        cp = self.L.llama_context_default_params()
        cp.n_seq_max, cp.n_ctx = 2 * n, 2 * n * length
        cp.n_batch = cp.n_ubatch = self.size
        cp.n_threads = cp.n_threads_batch = self.threads
        self.ctx = self.L.llama_init_from_model(self.model, cp)
        if not self.ctx:
            raise MemoryError("could not create the llama.cpp context")
        self.shape = (n, length)

    def use_threads(self, threads):
        self._free()
        self.threads = threads

    def _free(self):
        if self.ctx:
            self.L.llama_free(self.ctx)
            self.ctx = None

    def _decode(self, rows):
        """rows: (sequence, position, embedding, wants logits). Returns the logits that were asked for, in order."""
        out, b = [], self.batch
        for at in range(0, len(rows), self.size):
            part = rows[at:at + self.size]
            emb = np.stack([r[2] for r in part]).astype(np.float32, copy=False)
            ctypes.memmove(b.embd, emb.ctypes.data, emb.nbytes)
            b.n_tokens = len(part)
            for i, (seq, pos, _, want) in enumerate(part):
                b.pos[i], b.n_seq_id[i], b.seq_id[i][0], b.logits[i] = pos, 1, seq, int(want)
            if rc := self.L.llama_decode(self.ctx, b):
                raise RuntimeError(f"llama.cpp decode failed ({rc})")
            out += [np.ctypeslib.as_array(self.L.llama_get_logits_ith(self.ctx, i), (self.vocab,)).copy() for i, r in enumerate(part) if r[3]]
        return np.stack(out)

    def _restore(self, seq, emb):
        """Load the longest saved beginning of `emb` into a sequence. Returns how many positions it covers."""
        best, state = 0, None
        for known, saved in self.known:
            n = min(len(known), len(emb) - 1)  # the last position is always computed, because its logits are needed
            same = (known[:n] == emb[:n]).all(axis=1)
            n = n if same.all() else int(same.argmin())
            if n > best:
                best, state = n, saved
        if best:
            if not self.L.llama_state_seq_set_data(self.ctx, state, len(state), seq):
                return 0
            self.L.llama_memory_seq_rm(self.L.llama_get_memory(self.ctx), seq, best, -1)
        return best

    def start(self, prompts, room):
        self._context(len(prompts), max(p.shape[1] for p in prompts) + room)
        self.pos = [p.shape[1] for p in prompts]
        # Every sequence begins with the voice, and those without text differ only in length. So the longest one
        # without text holds the beginning of all others: read it once per voice and copy it.
        longest = max((p[1] for p in prompts), key=len)
        at = self._restore(1, longest)
        if at < len(longest) - 3:
            self._decode([(1, t, longest[t], t == len(longest) - 1) for t in range(at, len(longest))])
            state = (ctypes.c_uint8 * self.L.llama_state_seq_get_size(self.ctx, 1))()
            if self.L.llama_state_seq_get_data(self.ctx, state, len(state), 1):
                self.known = self.known[-3:] + [(longest.copy(), state)]
        rows = []
        for i, p in enumerate(prompts):
            for s in range(2):
                self.L.llama_memory_seq_rm(self.L.llama_get_memory(self.ctx), 2 * i + s, -1, -1)
                rows += [(2 * i + s, t, p[s, t], t == p.shape[1] - 1) for t in range(self._restore(2 * i + s, p[s]), p.shape[1])]
        return self._decode(rows).reshape(len(prompts), 2, -1)

    def step(self, slots, emb):
        rows = [(2 * i + s, self.pos[i], e, True) for i, e in zip(slots, emb) for s in range(2)]
        for i in slots:
            self.pos[i] += 1
        return self._decode(rows).reshape(len(slots), 2, -1)


class TorchBackend:
    """PyTorch: on a graphics card, or where llama.cpp does not run. Shorter prompts are padded on the left and masked."""
    name = "pytorch"

    def __init__(self, t3, device):
        self.t3, self.device = t3, device

    def _run(self, emb, positions):
        import torch
        with torch.inference_mode():
            out = self.t3.tfmr(inputs_embeds=emb, attention_mask=self.mask, position_ids=positions, past_key_values=self.past, use_cache=True)
            self.past = out.past_key_values
            return self.t3.speech_head(out.last_hidden_state[:, -1]).float().cpu().numpy().reshape(-1, 2, self.t3.speech_head.out_features)

    def start(self, prompts, room):
        import torch
        n, longest = len(prompts), max(p.shape[1] for p in prompts)
        emb = torch.zeros(2 * n, longest, prompts[0].shape[2])
        self.mask = torch.zeros(2 * n, longest, dtype=torch.long)
        for i, p in enumerate(prompts):
            emb[2 * i:2 * i + 2, longest - p.shape[1]:] = torch.from_numpy(p)
            self.mask[2 * i:2 * i + 2, longest - p.shape[1]:] = 1
        from transformers import DynamicCache
        self.mask, self.past, self.slots = self.mask.to(self.device), DynamicCache(), list(range(n))
        return self._run(emb.to(self.device), (self.mask.cumsum(-1) - 1).clamp(min=0))

    def step(self, slots, emb):
        import torch
        if slots != self.slots:  # some sentences are finished: drop their rows
            keep = torch.tensor([2 * self.slots.index(s) + k for s in slots for k in range(2)], device=self.device)
            self.past.batch_select_indices(keep)
            self.mask, self.slots = self.mask[keep], list(slots)
        self.mask = torch.cat([self.mask, self.mask.new_ones(len(self.mask), 1)], dim=1)
        x = torch.from_numpy(emb).to(self.device).repeat_interleave(2, 0)[:, None]
        return self._run(x, self.mask.sum(-1, keepdim=True) - 1)
