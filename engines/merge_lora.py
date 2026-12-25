"""Merge the BanglaBox LoRA adapter into T3 one tensor at a time.

Loading base + adapter + resized copy together needs about 6 GB of RAM. Reading through
memory maps and writing one tensor at a time keeps the peak low. The arithmetic is PEFT's
own for plain LoRA: W + (alpha / r) * B @ A, in float32.

    python merge_lora.py MODEL_DIR OUT.safetensors [--upstream-remap]
"""
import json
import os
import struct
import sys
from pathlib import Path

import torch
from safetensors import safe_open
from tokenizers import Tokenizer

# Same replacement upstream infer.py applies after loading the adapter.
REMAP_CHARS = {"ঢ": "ধ", "খ": "ক"}  # applied only with --upstream-remap


def main(model_dir, out_path, upstream_remap=False):
    root = Path(model_dir)
    cfg = json.loads((root / "checkpoint/adapter/adapter_config.json").read_text())
    if cfg["use_dora"] or cfg["use_rslora"] or cfg["fan_in_fan_out"] or cfg["rank_pattern"] or cfg["alpha_pattern"]:
        raise SystemExit("adapter uses a LoRA variant this script does not implement")
    scale = cfg["lora_alpha"] / cfg["r"]
    vocab_size = int((root / "checkpoint/NEW_VOCAB_SIZE.txt").read_text().strip())
    vocab = Tokenizer.from_file(str(root / "pretrained_models/tokenizer.json")).get_vocab()
    remap = {vocab[a]: vocab[b] for a, b in REMAP_CHARS.items()} if upstream_remap else {}

    base = safe_open(str(root / "pretrained_models/t3_cfg.safetensors"), "pt")
    lora = safe_open(str(root / "checkpoint/adapter/adapter_model.safetensors"), "pt")
    unused = set(lora.keys())
    prefix = "base_model.model."

    def merged(name):
        module, _, leaf = name.rpartition(".")
        if module in ("text_emb", "text_head"):
            key = next(k for k in (f"{prefix}{name}", f"{prefix}{module}.modules_to_save.{leaf}") if k in unused)
            unused.discard(key)
            w = lora.get_tensor(key).float().clone()
            if w.shape[0] != vocab_size:
                raise SystemExit(f"{name}: expected {vocab_size} rows, found {w.shape[0]}")
            for bad, donor in remap.items():
                w[bad] = w[donor]
            return w
        w = base.get_tensor(name).float()
        a, b = f"{prefix}{module}.lora_A.weight", f"{prefix}{module}.lora_B.weight"
        if leaf == "weight" and a in unused:
            w = w + scale * (lora.get_tensor(b).float() @ lora.get_tensor(a).float())
            unused.difference_update((a, b))
        return w

    names, header, offset = list(base.keys()), {}, 0
    for n in names:
        shape = list(base.get_slice(n).get_shape())
        if n in ("text_emb.weight", "text_head.weight"):
            shape[0] = vocab_size
        size = 4 * int(torch.tensor(shape).prod())
        header[n] = {"dtype": "F32", "shape": shape, "data_offsets": [offset, offset + size]}
        offset += size
    blob = json.dumps(header).encode()
    blob += b" " * (-len(blob) % 8)
    tmp = f"{out_path}.partial"
    with open(tmp, "wb") as f:
        f.write(struct.pack("<Q", len(blob)) + blob)
        for n in names:
            t = merged(n).contiguous()
            if list(t.shape) != header[n]["shape"]:
                raise SystemExit(f"{n}: shape mismatch {list(t.shape)}")
            f.write(t.numpy().tobytes())
    if unused:
        os.unlink(tmp)
        raise SystemExit(f"adapter tensors not applied: {sorted(unused)[:5]}")
    os.replace(tmp, out_path)
    print(f"merged {len(names)} tensors -> {out_path}")


if __name__ == "__main__":
    main(*sys.argv[1:3], upstream_remap="--upstream-remap" in sys.argv[3:])
