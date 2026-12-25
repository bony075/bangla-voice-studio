"""Extract the EMA weights of an F5-TTS training checkpoint as float32 safetensors. Never unpickles code."""
import sys

import torch
from safetensors.torch import save_file

src, dst = sys.argv[1:3]
ck = torch.load(src, map_location="cpu", weights_only=True, mmap=True)
print({k: (len(v) if hasattr(v, "__len__") else v) for k, v in ck.items()})
if "ema_model_state_dict" in ck:
    sd = {k.removeprefix("ema_model."): v for k, v in ck["ema_model_state_dict"].items() if k not in ("initted", "step", "update")}
else:
    sd = {k.removeprefix("ema_model."): v for k, v in ck.get("model_state_dict", ck).items()}
sd = {k: v.float().contiguous() for k, v in sd.items() if not k.startswith("mel_spec.")}
save_file(sd, dst)
print(len(sd), "tensors,", sum(v.numel() for v in sd.values()) // 10**6, "M parameters")
