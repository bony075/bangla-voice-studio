"""Choosing the next speech token. The same maths as the Hugging Face processors the upstream code uses, in NumPy:
between two llama.cpp steps it avoids waking PyTorch's threads, which would slow both down."""
import numpy as np


def next_token(logits, seen, rng, *, cfg_weight, repetition_penalty, temperature, min_p):
    """logits: [2, vocab] with and without the text. seen: ids already used, including the start token."""
    x = (logits[0] + cfg_weight * (logits[0] - logits[1])).astype(np.float64)
    used = np.fromiter(seen, dtype=np.int64)
    x[used] = np.where(x[used] < 0, x[used] * repetition_penalty, x[used] / repetition_penalty)
    x /= temperature
    p = np.exp(x - x.max())
    p[p < min_p] = 0.0  # p is relative to the most likely token here, which is what min-p compares with
    c = np.cumsum(p)
    return int(np.searchsorted(c, rng.random() * c[-1], side="right"))
