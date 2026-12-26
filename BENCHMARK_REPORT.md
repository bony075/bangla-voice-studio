# Benchmark report

Measured 20–21 December 2026 on an Intel i5-8365U laptop (4 cores, 16 GB RAM, no NVIDIA GPU), CPU only.

**Result: BanglaBox is the default engine.** Three engines (BanglaBox, OmniVoice, IndicF5 Bangladeshi) spoke Bangla that a speech recogniser understood almost perfectly, and all three kept the speaker's voice. Their small differences in accuracy are within what 10 sentences can show. BanglaBox was about 6 to 9 times faster than the other two and its licence allows commercial use. The fourth, Bangla Chatterbox 888k, was misheard more than half the time.

**No person has listened to and scored these samples.** Naturalness, accent, emotion and "does it really sound like them" are therefore unscored. The project brief gives those the most weight, so this is not a final quality ranking, and nothing here supports a claim of ElevenLabs-level quality.

## Head to head: three engines, same 5 sentences, two voices

One take per sentence, seed 1, each engine's Maximum Quality settings, no retries.

| Engine | Voice | Letters misheard (average) | Worst sentence | Voice similarity | Seconds of work per second of speech | Peak memory |
|---|---|---|---|---|---|---|
| **BanglaBox** | female | 0.0% | 0.0% | 0.753 | 7.7 | 3.7 GB |
| | male | 1.7% | 4.8% | 0.722 | 5.3 | 3.7 GB |
| **OmniVoice** | female | 0.6% | 2.9% | 0.694 | 65 | 4.8 GB |
| | male | 0.0% | 0.0% | 0.708 | 31 | 4.2 GB |
| **IndicF5 Bangladeshi** | female | 1.5% | 7.3% | 0.706 | 66 | 3.2 GB |
| | male | 0.4% | 1.8% | 0.654 | 31 | 3.1 GB |

Average over both voices: OmniVoice 0.3%, BanglaBox 0.8%, IndicF5 0.9% misheard. That gap is a few letters in total.

The female-voice runs were slower because the laptop was short of memory at the time, so compare speeds within one voice.

## BanglaBox and 888k: 9 sentences, two voices

| Engine | Voice | Letters misheard (average) | Worst sentence | Voice similarity | Seconds of work per second of speech |
|---|---|---|---|---|---|
| **BanglaBox** | female | 0.2% | 1.6% | 0.735 | 8.3 |
| | male | 0.9% | 4.8% | 0.725 | 6.9 |
| **Bangla Chatterbox 888k** | female | 51% | 89% | 0.711 | 7.9 |
| | male | 57% | 96% | 0.603 | 5.0 |

The 888k result was checked for mistakes in this app. The faster backend gives the same output as the original PyTorch model (same top choice 100% of the time), and its tokenizer knows every letter used. The weakness appears to be the model's own on this material.

What BanglaBox got wrong in 18 sentences:

- "ক্ষুদ্র" was heard as "পুত্র" (male voice).
- "এআই" was heard as "আই" and "ক্লোনিং" as "ক্লুনিং" (male voice).
- "কাটতাম" was heard as "কাকতাম" and "সন্ধ্যা" as "সন্ধ্য" (female voice).

## What the similarity number means

The score compares voice fingerprints (ECAPA-TDNN). It is not a percentage. These reference points were measured on the same recordings:

| Comparison | Score |
|---|---|
| Generated speech and the person it copies (three engines above) | 0.65 to 0.75 |
| Two halves of one real recording of the same person | 0.69 (female), 0.61 (male) |
| Generated speech and the other person | 0.07 to 0.18 |
| The female and the male reference recordings | 0.07 |

So the clones score about as close to the speaker as the speaker's own recording does to itself. The halves are short clips, which lowers their score, so this does not show that a clone is indistinguishable from the person.

## How it was measured

- **Letters misheard** is the character error rate: a Bengali Whisper model writes down the audio, and that is compared with the text after both are normalised. Spellings of the same sound (ষোল and ষোলো, উনিশশ and উনিশশো) count as equal; that rule was added after the runs and applied to every engine's stored transcripts. The recogniser makes mistakes of its own.
- **Sentences** are fixed in `bangla_voice/benchmark.py`: greeting, prose, formal, emotion, mixed Bangla and English, numbers, conjuncts, question and long. The head to head used prose, mixed, numbers, conjuncts and question.
- **Seconds of work** is generation time only, without model loading or checking.
- **Repeatability**: the same seed gave the same score on all five BanglaBox sentences that were run twice with the female voice.

## Limits of this benchmark

- **It may favour BanglaBox.** Both reference voices were published by BanglaBox's authors, and the female one is that model's default voice. They were used because their licence allows it and no recording of the owner was available.
- Two voices and one seed are a small sample.
- OmniVoice and IndicF5 need a transcript of the reference. Those were written automatically and not corrected; the female one has at least one doubtful word, which may hold these two engines back.
- Results on an NVIDIA GPU are unknown.

## Which recording you use matters

BanglaBox spoke four short sentences three times with each recording (12 single takes per row). Two of the sentences were chosen because the male voice had failed on them earlier, so its figures here are worse than in the tables above.

| Reference recording | Letters misheard | First word correct | Voice similarity |
|---|---|---|---|
| Female, 11.7 s | 0.6% | 12 of 12 | 0.69 |
| Female, cut to 4 s | 0.6% | 12 of 12 | 0.57 |
| Male, 4 s | 12.6% | 6 of 12 | 0.68 |
| Male, same clip repeated to 10 s | 9.9% | 5 of 12 | 0.70 |

- A longer recording made the clone sound closer to the speaker. It did not change how clearly the words came out.
- The male recording often made the model stumble on the first word, whatever its length. The cause inside the model is not known. If a voice keeps doing this, record a new clip.
- Adding silence before decoding did not help (11.2% against 11.3% misheard over 17 takes), so the app does not do it.

Maximum Quality mode reduces the problem by making new takes. In a 9-sentence male-voice script, the first version of the retry rule left three sentences with errors. The present stricter rule left two, and 7 of 9 sentences were heard perfectly.

## Speed (26 December 2026)

One 9-sentence script (about 32 s of audio) through the command line, on the i5-8365U laptop, with loading included. Every sentence was then transcribed and compared by the checker. The laptop throttles when hot and other programs were open, so times vary by about 30%; the two old runs show it.

| Version and mode | Female voice: time, misheard, similarity | Male voice: time, misheard, similarity |
|---|---|---|
| Before, Balanced (old default) | 234 s, 0.3%, 0.748 | 156 s, 1.3%, 0.723 |
| Now, Fast (default on this laptop) | 90 s, 0.3%, 0.730 | 86 s, 0.8%, 0.707 |
| Now, Balanced | 182 s, 0.3%, 0.745 | not run |

The very first run also measures the computer (107 s instead of 90 s). With the studio open and the engine loaded, 13.3 s of audio took 33 s.

Where the time went:

| Change | Evidence |
|---|---|
| Several sentences in one pass of the text model | One step: 55 ms for one sentence, 73 ms for four |
| The voice part of the prompt is read once | 4.0 s to 1.6 s for three sentences; with the F16 file the results differ by less than 0.001 |
| Fast: 3 decoder steps, no guidance in the first, 5 s of reference, sentences rendered together | Same speech tokens, 9 sentences: 36 s instead of 148 s. Similarity 0.735 against 0.742 (female), 0.697 against 0.712 (male); a different seed changes it by about 0.006 |
| Guidance is kept in the later steps | Dropping it there was faster and closer to the exact solution, but similarity fell to 0.723 and 0.682 |

Tried and not used: OpenVINO (no faster than PyTorch on this processor), an 8-bit decoder (about 10% faster, larger error), a second-order solver (much larger error), 8 threads on 4 cores (slower).

Not measured: an NVIDIA card, other processors, and any comparison by ear.

## Settings chosen from measurements

| Decision | Evidence |
|---|---|
| Run the BanglaBox text model in llama.cpp at full precision (F16) | Same output as PyTorch; 0.09 s per step instead of about 2.5 s when memory was short |
| Use the 8-bit file outside Maximum Quality | Same top choice 98.1% of the time, 0.05 s per step |
| 6 decoder steps instead of 10 outside Maximum Quality | On 3 sentences, the same words heard (no errors) and voice similarity 0.745 against 0.744 with 10 steps; the decoder took about 25% less time and the 8-bit file uses 0.5 GB less memory. Not yet compared by ear |
| Keep BanglaBox's repaired letter "খ", which the published script replaces | 7.9% misheard with the repair, 24% to 29% without, on one test sentence |

## Run it yourself

```bash
./studio.sh benchmark --voice "My voice" --engines banglabox omnivoice indicf5
```

Then open **Quality Benchmark** in the studio, listen without seeing the engine names, and score each sample. The studio combines your scores with the brief's weights (identity 30, naturalness 25, pronunciation 25, style 10, clarity 5, consistency 5). Raw results and audio for this report are in `data/test-library/benchmarks/`.
