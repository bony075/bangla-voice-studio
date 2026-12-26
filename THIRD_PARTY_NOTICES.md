# Third-party notices

Bangla Voice Studio's own code may be used under the MIT license. It downloads and runs the models and
libraries below, each under its own license. Nothing here is legal advice: check the licence of every
model you use for your purpose, especially for commercial work.

## Models (downloaded at pinned revisions, not redistributed with this project)

| Model | Source @ revision | Licence | Notes |
|---|---|---|---|
| BanglaBox | EMTIAZZ/banglabox-bangladeshi-bangla-tts @ b3766b4 | MIT | Fine-tune of Resemble AI's Chatterbox. This app merges its LoRA adapter into the T3 weights and converts them to GGUF locally |
| Chatterbox base (S3Gen, voice encoder, tokenizer) | shipped inside BanglaBox | MIT, © Resemble AI | |
| Bangla Chatterbox 888k | EMTIAZZ/bangladeshi-bangla-tts-chatterbox-888k @ 37fdafff | MIT | |
| OmniVoice | k2-fsa/OmniVoice @ 3fc979d | Weights CC-BY-NC-4.0, code Apache-2.0 | **Not for commercial use.** The studio labels it that way |
| IndicF5 Bangladeshi | actorcritic/IndicF5_Bangladeshi @ 5b97c40 | MIT according to its model card | Fine-tune of ai4bharat/IndicF5, whose own repository is gated with terms. Training data is not described. Treat commercial use as unclear |
| Vocos mel 24 kHz | charactr/vocos-mel-24khz @ 0feb3fd | MIT | Vocoder for IndicF5 |
| Bengali Whisper medium (CTranslate2) | SayedShaun/bengali-whisper-medium-ct2 @ 32da13b | Apache-2.0 | Speech checker and transcripts |
| ECAPA speaker model | speechbrain/spkrec-ecapa-voxceleb @ 0f99f2d | Apache-2.0 | Voice similarity |
| Silero VAD | silero-vad 6.2.0 (pip) | MIT | Silence detection |

## Main libraries

| Library | Licence |
|---|---|
| PyTorch, torchaudio | BSD-3-Clause |
| llama.cpp via llama-cpp-python 0.3.38 (0.3.36 on Windows), gguf | MIT |
| Hugging Face transformers, accelerate, peft, diffusers, safetensors, tokenizers | Apache-2.0 |
| Resemble Perth watermarker (resemble-perth) | MIT |
| s3tokenizer | Apache-2.0 |
| omnivoice (code) | Apache-2.0 |
| f5-tts, x-transformers, torchdiffeq, vocos | MIT |
| encodec (installed as a dependency of vocos; not used at run time) | CC-BY-NC-4.0 |
| faster-whisper, CTranslate2 | MIT |
| SpeechBrain | Apache-2.0 |
| librosa | ISC |
| soundfile | BSD-3-Clause |
| soxr (python-soxr) | LGPL-2.1-or-later, dynamically linked |
| frozendict | LGPL-3.0, dynamically linked |
| bnnumerizer, bnunicodenormalizer | MIT |
| jieba, pypinyin (imported by f5-tts) | MIT |
| gradio (installed as a dependency of omnivoice; not used) | Apache-2.0 |
| MCP Python SDK | MIT |
| psutil | BSD-3-Clause |
| NumPy, SciPy | BSD-3-Clause |
| uv, huggingface_hub | Apache-2.0 / MIT |
| FFmpeg | LGPL/GPL. Not bundled: the system's own FFmpeg is used |

The full list with exact versions is in `engines/*.lock`. Each package's licence file is inside its environment (`envs/<name>/lib/python3.12/site-packages/<package>.dist-info/`).
