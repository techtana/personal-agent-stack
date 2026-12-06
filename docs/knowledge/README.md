# Knowledge base

What a newcomer needs to understand about the subjects this stack is built on. These files explain the domain:
what the ideas are, the numbers that matter, what we measured, and where to read more. They do not repeat setup
steps ([manuals](../manuals/)), choices and their reasons ([design/DECISIONS.md](../design/DECISIONS.md)) or the raw
research notes ([research/](../research/README.md)); they link to them.

Files are kept current: when understanding improves, the explanation is rewritten and a dated line is added under
**Changes** at the bottom of the file.

## Reading order

**Start here**

1. [local-llm-inference.md](local-llm-inference.md): how a model runs on one consumer GPU: weights, quantization,
   VRAM versus RAM, the KV cache, prefill and decode speed, mixture-of-experts offload, Ollama settings. For anyone
   who changes `machines/*.yaml` or wonders why the 9B beat the 35B here.
2. [llm-gateway-and-routing.md](llm-gateway-and-routing.md): how clients talk to models through LiteLLM: the
   OpenAI and Anthropic formats, tool calls, aliases, routers, retries, hooks, and Claude Code on a gateway. For
   anyone who touches `infrastructure/litellm/` or `scripts/stacklib/litellm_build.py`.

**Foundations for the private-first plans**

3. [privacy-for-llm-systems.md](privacy-for-llm-systems.md): the privacy boundary, why advice is not enforcement,
   detecting personal data, secrets and sensitive media, consent, measuring a detector, and identity basics. For
   anyone working on the privacy gate (S1-S8) or reviewing a plan.
4. [confidential-computing.md](confidential-computing.md): how a cloud VM can process data its provider cannot read:
   SEV-SNP, TDX, attestation, key brokers, and what the provider still sees. For Plan A.

**Running it on Windows**

5. [windows-service-hosting.md](windows-service-hosting.md): processes, consoles, job objects, Smart App Control,
   pid files, the tray app and Task Scheduler. For anyone debugging a service that will not start or stay up.
6. [agent-file-isolation.md](agent-file-isolation.md): accounts, NTFS permissions and why an agent's own settings
   cannot keep it out of personal files. For the isolation plan.

- [tk-desktop-ui.md](tk-desktop-ui.md): how the tray, the installer and voice typing's buttons are built with
  Tkinter: the event loop and its one thread, ttk themes and styles, rounded corners from stretched pictures, and the
  Tk bugs on Windows that cost time. For anyone changing `scripts/tray.py`, `scripts/installer.py` or
  `scripts/stacklib/theme.py`.

**Drives**

- [storage-and-drives.md](storage-and-drives.md): sequential and random reads, latency, USB link speeds, why a
  USB-C plug's orientation can matter, and why models can live on a USB drive but tools cannot. For anyone choosing
  folders in the installer or reading the **Check drive speed** step.

**The web**

- [blocked-sites.md](blocked-sites.md): why an AI that reads the web needs a blocklist, where the lists come from,
  false positives, what matching costs, and where blocking can and cannot be enforced. For anyone working on
  `policy/web-filter.yaml`, `stacklib/webfilter.py` or the audit's web checks.

**Agents and how the stack improves**

7. [coding-agents-and-self-improvement.md](coding-agents-and-self-improvement.md): agent loops, subagents,
   instruction and memory files, skills, MCP, and the human-gated retro and eval loop. For anyone editing `agents/`,
   skills or the retro.
8. [llm-observability-and-cost.md](llm-observability-and-cost.md): tokens, prices, latency, traces and spans, what
   to log and what not to, and the tray's usage figures. For anyone reading the Usage tab or changing tracing.

**Multimodal: images, video, music, speech and routing**

9. [media-generation-on-local-gpus.md](media-generation-on-local-gpus.md): how diffusion models make images, video
   and music, how they use memory, ComfyUI, model families and licences, hardware tiers and sharing one GPU with the
   chat model. For anyone working on ComfyUI or the GPU mode.
10. [video-with-audio.md](video-with-audio.md): a chain of models versus one joint audio-video model, the hardware
    rule, the software that runs LTX-2, and mixing sound to a loudness target. For the video packages.
11. [speech-and-vision.md](speech-and-vision.md): dictation with Whisper, voices with Kokoro, reading images with the
    chat model, and the privacy points. For the vision and speech packages.
12. [routing-across-models-and-media.md](routing-across-models-and-media.md): decision trees for every routing
    stage, from what kind of request it is to who owns the GPU, and what happens when things change mid-chat. For
    the "Auto" router and the GPU mode.

- [text-to-speech.md](text-to-speech.md): how read aloud turns text into speech: normalisation, phonemes and
  front-ends (espeak-ng, misaki, the Thai front-end), Kokoro, Piper and Windows voices, ONNX Runtime on the CPU and
  GPU, pieces and pauses, choosing voices with a Whisper round trip, and licences of weights and training data. For
  anyone working on `scripts/stacklib/dictation/tts.py` or `speak.py`.

**Photo search**

13. [photo-search.md](photo-search.md): vectors, SigLIP 2 for "what is in it" and DINOv2 for "the same thing",
    tiles for small objects, PCA whitening, SIFT and RANSAC to prove a crop, the GPU hand-off and the privacy
    controls. For anyone working on `photosearch/`.

**Elsewhere in the repo**

- UX: the `/ux-rules` skill carries its own researched catalog of 122 UX rules with evidence grades and sources, in
  [.claude/skills/ux-rules/references/](../../.claude/skills/ux-rules/references/README.md).
- Raw research and critiques from 2026-10-24: [research/README.md](../research/README.md).
- Anthropic API facts used by the gateway: [research/anthropic-facts-2026-10.md](../research/anthropic-facts-2026-10.md).

## Glossary

The domain's terms in plain words are in [GLOSSARY.md](GLOSSARY.md). The project's own names for its parts and its
acronyms are in the learning page's glossary, [../learn/how-personal-agent-stack-works.md](../learn/how-personal-agent-stack-works.md#glossary-and-acronyms).

## Changes

- 2026-11-01: first version: eight topic files, reading order and glossary.
- 2026-11-01: four multimodal chapters (9-12) and their glossary terms.
- 2026-12-05: three topic files (Tk desktop UI, blocked sites, text to speech); glossary moved to GLOSSARY.md.
