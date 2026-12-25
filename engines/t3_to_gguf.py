"""Convert a Chatterbox T3 checkpoint (a Llama backbone with speech logits) to GGUF for llama.cpp.

Inputs are fed as embeddings, so only the transformer and the speech head are stored.

    python t3_to_gguf.py T3.safetensors OUT.gguf [q8_0|f16|f32]
"""
import math
import os
import sys

import gguf
import numpy as np
from safetensors import safe_open

HEADS, CTX = 16, 4096
TYPES = {"q8_0": gguf.GGMLQuantizationType.Q8_0, "f16": gguf.GGMLQuantizationType.F16, "f32": gguf.GGMLQuantizationType.F32}
NAMES = {"self_attn.q_proj": "attn_q", "self_attn.k_proj": "attn_k", "self_attn.v_proj": "attn_v", "self_attn.o_proj": "attn_output",
         "mlp.gate_proj": "ffn_gate", "mlp.up_proj": "ffn_up", "mlp.down_proj": "ffn_down",
         "input_layernorm": "attn_norm", "post_attention_layernorm": "ffn_norm"}


def permute(w):
    """llama.cpp's rotary layout interleaves what Hugging Face stores as two halves."""
    return w.reshape(HEADS, 2, w.shape[0] // HEADS // 2, *w.shape[1:]).swapaxes(1, 2).reshape(w.shape)


def rope_factors(dim=64, base=500000.0, factor=8.0, low=1.0, high=4.0, orig=8192):
    """Llama-3 rope scaling as used in llama_configs.LLAMA_520M_CONFIG_DICT."""
    out = []
    for f in 1.0 / (base ** (np.arange(0, dim, 2, dtype=np.float64) / dim)):
        wave = 2 * math.pi / f
        if wave < orig / high:
            out.append(1.0)
        elif wave > orig / low:
            out.append(factor)
        else:
            smooth = (orig / wave - low) / (high - low)
            out.append(1 / ((1 - smooth) / factor + smooth))
    return np.array(out, dtype=np.float32)


def main(src, dst, kind="q8_0"):
    qt = TYPES[kind]
    with safe_open(src, "np") as f:
        pre = "t3." if any(k.startswith("t3.") for k in f.keys()) else ""
        get = lambda k: f.get_tensor(pre + k).astype(np.float32)
        head = get("speech_head.weight")
        layers = 1 + max(int(k.split("layers.")[1].split(".")[0]) for k in f.keys() if "tfmr.layers." in k)
        dim = head.shape[1]
        tmp = dst + ".partial"
        w = gguf.GGUFWriter(tmp, "llama", use_temp_file=True)
        w.add_name("chatterbox-t3")
        w.add_block_count(layers)
        w.add_context_length(CTX)
        w.add_embedding_length(dim)
        w.add_feed_forward_length(f.get_slice(pre + "tfmr.layers.0.mlp.up_proj.weight").get_shape()[0])
        w.add_head_count(HEADS)
        w.add_head_count_kv(HEADS)
        w.add_key_length(dim // HEADS)
        w.add_value_length(dim // HEADS)
        w.add_rope_dimension_count(dim // HEADS)
        w.add_rope_freq_base(500000.0)
        w.add_layer_norm_rms_eps(1e-5)
        w.add_vocab_size(head.shape[0])
        w.add_file_type({"q8_0": 7, "f16": 1, "f32": 0}[kind])
        w.add_tokenizer_model("no_vocab")
        w.add_tensor("rope_freqs.weight", rope_factors(dim // HEADS))
        # Never looked up (inputs are embeddings) but the architecture requires it.
        w.add_tensor("token_embd.weight", get("speech_emb.weight"))
        w.add_tensor("output_norm.weight", get("tfmr.norm.weight"))
        w.add_tensor("output.weight", head)
        for i in range(layers):
            for hf, gg in NAMES.items():
                t = get(f"tfmr.layers.{i}.{hf}.weight")
                if gg in ("attn_q", "attn_k"):
                    t = permute(t)
                if t.ndim == 1 or kind == "f32":
                    w.add_tensor(f"blk.{i}.{gg}.weight", t)
                else:
                    w.add_tensor(f"blk.{i}.{gg}.weight", gguf.quants.quantize(t, qt), raw_dtype=qt)
        w.write_header_to_file()
        w.write_kv_data_to_file()
        w.write_tensors_to_file()
        w.close()
    os.replace(tmp, dst)
    print(f"wrote {dst} ({os.path.getsize(dst) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main(*sys.argv[1:4])
