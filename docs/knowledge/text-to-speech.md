# Text to speech

## What this is and why the project needs it

Text to speech (TTS) is software that reads written words out loud in a human-sounding voice. The stack uses it for
one feature: select text in any app, press the speaker button or Ctrl+Alt+S, and hear it read. The owner wanted that
to run on the owner's own PC, with no text sent to a cloud service. That rule shapes every choice below: small open
models, a short list of Python packages that Windows will let run, and voices for several languages whose
licences have to be read one by one. The short overview of TTS inside the wider speech and vision picture is in
[speech-and-vision.md](speech-and-vision.md#text-to-speech); this file goes deeper and does not repeat it.

## The ideas, built up from zero

Start with how a person reads aloud. You look at "Dr. Lee paid $5 on 3 May." and you quietly decide that "Dr." is
"Doctor", "$5" is "five dollars" and "3" is "the third". Then you decide how each word sounds, which depends on
the language and sometimes on context. Then you move your mouth. A TTS system splits the work in the same three
places. (This three-stage picture is general background; the repository's sources describe the project's own
parts, not TTS theory.)

**Text normalisation** turns written shorthand into plain words: numbers, abbreviations, symbols. The project does a
light version of this itself. Before speaking, it strips Markdown and Logseq markup, replaces a URL by its host
name, and puts a full stop at the end of every line (design plan, decision A6).

**The front-end** (also called grapheme-to-phoneme, or G2P) turns letters into **phonemes**, the sound units of a
language. A **grapheme** is a written unit, such as a letter. English spelling is a poor guide: "though", "through"
and "tough" end in the same letters and sound different, so a program needs a dictionary and rules. The usual
notation for phonemes is the **International Phonetic Alphabet (IPA)**, a standard set of symbols for speech sounds.
The project uses **espeak-ng**, an open speech synthesiser, only as this front-end: text goes in, IPA comes out.
espeak-ng is licensed GPL-3.0, and the project loads its DLL as a separate library through three ctypes calls
(plan, decision A3).

**The model** takes the phonemes and produces sound. Neural TTS models usually do this in two steps: an
**acoustic model** predicts what the sound should look like over time (pitch, rhythm, timbre), and a **vocoder**
turns that picture into an actual waveform, a long list of numbers that a speaker plays. How Kokoro divides
these steps inside its 82 million parameters is source not recorded in this repository.

What the project does record about Kokoro-82M is its interface. The input is a list of integer ids, one per IPA
symbol, with a 0 at each end as padding. A **style vector** carries the voice: each voice is a table with one row per
possible input length, and the code picks the row that matches the number of tokens (`tts.py`, `Kokoro._infer`). A
**speed** number scales the pace. The output is audio at 24 kHz, meaning 24,000 samples per second. So a "voice" in
Kokoro is not a separate model. It is a small file (about 0.5 MB each, per `config/installer.yaml`) that steers one
shared model, which is why one download gives dozens of voices.

**Why punctuation must be put back.** Kokoro takes pauses and the rising tone of a question from punctuation symbols
in its input. espeak-ng drops punctuation. So the project cuts the text into words and punctuation, sends only the
words through espeak-ng, and puts the punctuation back between the results (`speak.split_punctuation`; lesson
2026-11-08). An analogy: a script with the stage directions torn out. The actor can still say the words, but not the
way the writer meant. The analogy stops at one point: the model does not read stage directions as commands. It has
learnt that a comma symbol tends to be followed by a short pause.

**Other languages need other front-ends.** espeak-ng works for many languages, but Kokoro v1.1-zh (Mandarin) was
trained on a different phoneme scheme. It reads zhuyin letters, with Chinese characters standing in for some finals
and with tone digits; its own tokenizer has 172 tokens. Only **misaki**, the open G2P library from Kokoro's author,
produces those, through its `ZHG2P` class in version 1.1 (lesson 2026-11-08; state item 39). For Thai, the project
carries a front-end of its own in `scripts/stacklib/dictation/thai/`. **pythainlp** cleans the text and **tltk**
turns it into IPA with tone digits. A tone is a pitch pattern that changes a word's meaning, as in Thai and Mandarin.
English words inside Thai or Chinese text go back through espeak-ng.

**Piper voices** are a second family. Piper uses VITS models (config/installer.yaml). Its output is 22.05 kHz, so the
project resamples it linearly to the 24 kHz the player expects. Piper's input ids follow the convention of
`piper-phonemize`: a start symbol, a pad, then each phoneme followed by a pad, then an end symbol. The ids come from
the voice's own `.onnx.json` file. The project writes this out itself on top of ONNX Runtime and espeak-ng, because
`piper-tts` has been GPL-3.0 since 1.3 and `sherpa-onnx` 2.0 dropped espeak-ng (decision log, Piper entry).

**Windows voices** are the third family. Windows ships its own speech engine, SAPI (Speech Application Programming
Interface), and a newer set called OneCore voices. The project drives them through `comtypes`. Asking for a memory
stream with format type 26 returns 24 kHz, 16-bit, mono sound, the same format as Kokoro, so one player serves all
(lesson 2026-11-08). They need no download, but they sound flatter.

**ONNX Runtime** is the program that runs these models. **ONNX** (Open Neural Network Exchange) is a file format for
models; the runtime loads the file and runs it on the CPU or the GPU. Two traps appeared. First, DirectML, a
Windows route to any GPU, failed on Kokoro's ConvTranspose layers ("The parameter is incorrect"), so the project
uses `onnxruntime-gpu` with CUDA instead. Second, `onnxruntime-gpu` does not satisfy a dependency on plain
`onnxruntime`. faster-whisper asks for the plain one, and installing it put the CPU build back on top. Both write the
same folder, so the last installed owns the DLLs and CUDA silently vanished. The fix is to treat both together as
broken, remove the CPU one and reinstall the GPU one with `--reinstall --no-deps`.

**int8 versus fp32.** A model's numbers are normally stored as 32-bit floating-point values (fp32). int8 stores them as
8-bit integers, which makes the file about four times smaller. It does not make Kokoro faster here. On the CPU,
fp32, fp16 and int8 ran at the same speed; int8 only saved memory (0.3 GB against 0.5 GB). On the GPU, int8 was slower
(5-6x real time against 12-20x).

**Real-time factor.** This measures speed as how much speech you get per second of work:

real-time factor = seconds of speech made / seconds of computing

Here "x real time" means that factor. Above 1 means faster than playback, so reading can start before the text is
finished. One worked example from the plan: 17.6 s of speech made in 5.0 s on the CPU is 17.6 / 5.0 = 3.5x. On the
GPU, 18.6 s in 0.86 s is 18.6 / 0.86 ≈ 21.6x (the plan's own summary gives 12-20x for fp32 over several
measurements). The factor ignores the model's load time, so a short text can still start late.

**Pieces and running ahead.** A listener hears nothing until the first piece is ready, so long pieces mean long silence.
A 320-character piece took about 6 s on the CPU and left a gap after the first sentence. The project now makes each
sentence its own piece (first up to 120 characters, later up to 160), makes the first alone, then makes later ones in
worker threads while earlier ones play, up to 30 s of speech ahead on the CPU and 60 s on the GPU. When the
processors are over 85% busy it drops to one at a time (decision A12).

**Silence and pauses.** Every voice puts its own silence around a sentence: Kokoro 0.25-0.36 s before and 0.4-0.7 s
after; Zira, a Windows voice, 0.1 s and 0.77 s. Adding a configured gap on top gave sentence gaps near 0.8 s and
paragraph gaps only 0.35 s longer. So the project first trims each piece to 40 ms of silence at each end (threshold
-40 dBFS, decibels relative to full scale), then adds the configured pause. One worked example: a sentence gap is
40 + 300 + 40 = 380 ms, and the measured gap was 0.38 s. A paragraph gap is 40 + 1000 + 40 = 1,080 ms, measured
1.04-1.08 s.

**Picking voices by listening, without a listener.** The project ran each voice's output back through Whisper, the
speech-to-text model, and compared what it heard with the text. The **character error rate** (CER) counts wrong
characters as a share of all characters. For Mandarin the project also counted toneless pinyin syllable errors.
Whisper also gives each segment an `avg_logprob`, the average log-probability it assigned to its own words; a higher
(less negative) value means a clearer voice. It served as a tiebreaker. This measures how understandable a voice is. It
does not measure whether it sounds pleasant, which only a listener can judge.

## Rules of thumb and typical numbers

All measurements are from the reference machine (6 of 12 CPU threads, RTX 3060 12 GB), 2026-11-08 unless stated.

| Fact | Number | Source |
|---|---|---|
| Kokoro-82M size | 82 million parameters, Apache-2.0 weights | speech-and-vision.md |
| Kokoro weight files | fp32 326 MB, int8 92 MB; RAM 0.5 / 0.3 GB | config/installer.yaml |
| Kokoro on CPU, speed | 3.3x real time (6 threads); 2.2x with 3 threads | plan, Measurements |
| Kokoro on CPU, two runs at once | 4.3x; three runs 5.0x | plan, Measurements |
| Kokoro on GPU, fp32 | 18.6 s of speech in 0.86 s; 1.0 GB VRAM | plan; state item 36 |
| First speech after request | 0.85 s (GPU), 1.74 s (CPU), Kokoro loaded | state item 36 |
| Kokoro load | 1.2-2.3 s on CPU | plan |
| Piper voices | 3.3-3.7 s of speech in 0.14-0.15 s (Dmitri, VAIS-1000); Thorsten high 3.8 s in 0.87 s | state item 37 |
| Mandarin (Kokoro v1.1-zh) | 3.2x CPU, 10x GPU; +0.87 GB RAM (fp32); +658 MiB GPU | state item 39 |
| Thai (Kokoro Thai) | 3.2-3.5x CPU, 11-13x GPU; +0.75 GiB RAM; +1,055 MiB GPU | state item 40 |
| Windows voices | 6 s of speech in 0.02-0.05 s | plan, Measurements |
| tltk before and after regex cache | 0.3-1.2 s a sentence, then 30-105 ms | state item 40; lesson 2026-11-08 |
| Pause gaps measured | 0.38 s sentence, 0.68 s item, 1.04-1.08 s paragraph, 1.58 s break | plan, Measurements |
| Piper sample rate | 22.05 kHz, resampled to 24 kHz | tts.py `resample` docstring |

## Common misconceptions and edge cases

**"A voice is a model."** In Kokoro it is a 0.5 MB style table. In Piper it is a whole model, 63 to 114 MB for the voices
listed (installer.yaml `size_mb`).

**"Easy sentences show which voice is best."** They do not. All 100 Mandarin voices read four plain sentences right in
the round trip. Only a tongue twister, words with several readings and long sentences separated them (lesson
2026-11-08). Upstream's sample voice, zf_001, came last of the 55 female voices, so the project never defaults to a
sample voice unmeasured.

**"A wrong reading means a bad voice."** Every Mandarin voice read 上调 as shàng diào. That comes from the pypinyin
dictionary in the front-end, not the voice (state item 39).

**"The error rate is the voice's fault."** For Thai, the 3.1-4.9% character errors came mostly from Whisper's own tone
marks (state item 40), and Whisper writes digits where the front-end says Thai number words, so a number sentence's
error rate is not 0 even when read correctly.

**"A package's declared dependencies are all needed."** `tltk` 1.11 declares scikit-learn ~=1.2, which has no Python
3.14 wheels. Only its `th2ipa` function is needed. The project installs it with `--no-deps` and proved the output
identical to the full install on 4,004 inputs (lesson 2026-11-08).

**Open weights, closed data.** A licence on the weights does not cover the training data. Piper voices are nearly
all fine-tuned from `en_US-lessac`, whose Blizzard 2013 data is licensed for research only. Kokoro Thai's own code
shows it was distilled from OmniVoice, whose weights are CC-BY-NC because of their training data (Emilia). Kokoro
v1.1-zh uses recordings from LongMaoData that the model card calls "freely and permissively granted", with no public
licence text. The project offers these voices, marked as such, at the owner's choice (DECISIONS.md).

**Edge case, English words inside Chinese text** come out as "❓" and are dropped unless an English fallback is given.
The project passes them to espeak-ng (lesson 2026-11-08).

## How the project uses it

All code lives in `scripts/stacklib/dictation/`: `tts.py` (the engines: `Kokoro`, `KokoroZh`, `KokoroTh`, `Piper`,
`WindowsVoices`, and `Speech`, which picks one), `speak.py` (text cleanup, language detection, pieces, pauses,
`ModelPack`), `espeak.py`, `player.py` and `reader.py`. The Thai front-end is in `thai/` (`g2p.py`, `model.py`,
`normalize.py`). Voice and pack lists, pinned revisions and licence marks are in `config/installer.yaml` (`kokoro`,
`voice_packs`, `kokoro_zh`, `kokoro_th`).

Settings in the machine profile include `read_aloud.enabled` (off by default), `read_aloud.device` (`auto`, `gpu` or
`cpu`), `read_aloud.kokoro` (fp32 or int8), `read_aloud.packs` (which extra voice sets are on),
`read_aloud.voices` (voice per language), and the pauses `pause_sentence_ms` 300, `pause_item_ms` 600,
`pause_paragraph_ms` 1000, `break_ms` 1500 every `break_every` 5 sentences. On the GPU, Kokoro runs fp32 only. A
failed GPU run moves it to the CPU until voice typing restarts.

What was left out, and why (full reasons in [../design/DECISIONS.md](../design/DECISIONS.md)):

- Kokoro-FastAPI: needs PyTorch and its own Smart App Control test; it stays planned for Open WebUI.
- `phonemizer` and `kokoro-onnx`: a long dependency chain.
- `piper-tts` and `sherpa-onnx`: licence and espeak-ng reasons above.
- DirectML: failed on Kokoro (above).
- Piper's Thai and Chinese voices: trained on non-commercial data, so no cleaner than Kokoro's.
- Arabic and Indonesian Piper voices: recordings without a clear licence.
- GPU-only models such as CosyVoice3 (about 5 GB): the owner chose to leave them for later.
- Japanese, Arabic, Cantonese, Korean: not built (state item 37).

## What we found

- 2026-11-08, Kokoro on CPU and Windows voices, first version of read aloud: see the Measurements section of
  [the plan](../design/plans/2026-11-08-read-aloud.md) and [state.md, item 36](../../memory/state.md). Whisper heard the
  output back word for word, except that "github.com" came back as "GitHub, Calm".
- 2026-11-08, GPU and parallel pieces: 18.6 s of speech in 0.86 s on the card; parallel CPU runs raised 3.3x to 4.3x;
  the mixed CPU build of onnxruntime was found on the reference machine, which had silently disabled CUDA (state item 36).
- 2026-11-08, Piper voices: Whisper small on the CPU heard the German sentence word for word and the Russian and
  Vietnamese ones with one word off each (state item 37).
- 2026-11-08, Mandarin: 100 voices ranked by a Whisper round trip; 97 had no wrong syllable on four easy sentences, 45
  had none on six hard ones (state item 39).
- 2026-11-08, Thai: 12 voices at 3.1-4.9% character errors; a regex cache made tltk about 10x faster with identical
  output (state item 40).

## Open questions

- Nobody has heard the output through the speakers. Every check used WAV files or silence (plan, "Not verified").
- Kokoro's other languages (French, Spanish, Hindi, Italian, Portuguese) were phonemised, not listened to.
- Mandarin in Traditional characters, and Thai text with rare names or Pali and Sanskrit words, are untested.
- Japanese, Arabic, Cantonese, Korean and Indonesian have no voice. Which clean option, if any, will exist is source not
  recorded.
- A Whisper round trip measures clarity, not naturalness. The project has no recorded method for the second.
- The tray's read aloud row and the installer's More voices were checked in renders and unit tests, not in the live app.

## Sources and further reading

Links are Hugging Face pages built from the repository ids named in this repository; years are not recorded there.

| Title | Author / org | Year | Link | Good for |
|---|---|---|---|---|
| Kokoro-82M | hexgrad | source not recorded | https://huggingface.co/hexgrad/Kokoro-82M | the model and its voices |
| Kokoro-82M v1.0 ONNX export | onnx-community | source not recorded | https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX | the files the project runs |
| Kokoro-82M v1.1-zh | hexgrad | source not recorded | https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh | Mandarin model card, data statement |
| wayu-kokoro-thai-v1 | kunato | source not recorded | https://huggingface.co/kunato/wayu-kokoro-thai-v1 | Thai model and front-end |
| piper-voices | rhasspy | revision of 2026-11-02 | https://huggingface.co/rhasspy/piper-voices | Piper voice files and configs |
| espeak-ng, misaki, pythainlp, tltk | their authors | source not recorded | none recorded in the repository | front-ends |
| [Speech and vision](speech-and-vision.md) | this project | 2026 | local | the wider speech picture |
| [Read aloud plan](../design/plans/2026-11-08-read-aloud.md) | this project | 2026 | local | decisions A1-A15, measurements |

## Changes

- 2026-12-05: first version.
