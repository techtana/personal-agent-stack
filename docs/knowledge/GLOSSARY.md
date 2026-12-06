# Glossary

Terms from the subjects the stack is built on, in plain words. The project's own names for its parts are in the
learning page's glossary: [../learn/how-personal-agent-stack-works.md](../learn/how-personal-agent-stack-works.md#glossary-and-acronyms).

| Term | Meaning |
|---|---|
| 9-slice picture | A small image cut into nine parts (corners kept, edges and middle stretched) so it can fill any size; how the tray draws rounded controls. |
| Agent loop | A model that calls tools, reads the results and decides the next step until the task is done. |
| Alias | A model name the gateway exposes (for example `local-primary`) that maps to one or more real deployments. |
| Allow list / deny list | A list of the only sites allowed (allow) or of sites refused while all others pass (deny). |
| Attestation | A signed report from the CPU that says what software a confidential VM booted, checked before it gets keys. |
| ComfyUI | A local program that runs image, video, audio and music models as workflows of nodes, with an HTTP API. |
| Confidential VM | A virtual machine whose memory is encrypted by the CPU, so the host and cloud provider cannot read it. |
| Context length (`num_ctx`) | How many tokens a model can consider at once: prompt plus answer. Costs memory through the KV cache. |
| Data class | The label on a deployment saying whether data sent there stays private (`private`) or leaves (`external`). |
| Decode | Generating the answer one token at a time; usually limited by memory bandwidth. |
| Department | One of the six agent roles (`app-dev`, `testing`, `security`, `devops`, `code-review`, `docs`), defined in `agents/*.yaml`. |
| Deployment | One concrete model behind the gateway (a provider, a model name and its options). |
| Diffusion model | A model that makes an image, video or sound by removing noise from a random start, one step at a time. |
| Distilled model | A version trained to finish in far fewer steps (4-8 instead of 20-50), with a small loss in quality. |
| Ducking | Lowering music automatically while a voice speaks. |
| Embedding | A list of numbers that represents the meaning of a text, used for search and similarity. |
| Eval gate | A set of tests a prompt or routing change must not get worse on before it is merged. |
| Foley | Sound effects made to match what happens on screen: steps, doors, impacts. |
| Front-end (G2P) | The part of a text-to-speech system that turns letters (graphemes) into sound units (phonemes). |
| GGUF | The file format llama.cpp and Ollama use to store a model's weights and metadata. |
| GPU mode | The planned tray switch that gives the GPU to chat (Ollama) or to media (ComfyUI). |
| IPA | International Phonetic Alphabet: the standard symbols for speech sounds; Kokoro reads IPA. |
| Job object | A Windows group of processes; with kill on close, all of them end when the job closes. |
| Joint audio-video model | One model that makes picture and sound together in one pass (LTX-2.x). |
| KV cache | Memory that holds what the model has already read, so it does not reread the whole context for each token. |
| Latent | The compressed form of an image, video or sound that a diffusion model works on. |
| LUFS | Loudness units relative to full scale: the unit for how loud a mix sounds; -16 LUFS is a common web target. |
| MCP | Model Context Protocol: a standard way for an agent to call tools provided by a separate server. |
| mmap | Mapping a file into memory so the operating system loads pages on demand instead of copying the whole file. |
| MoE (mixture of experts) | A model that uses only a few of its many sub-networks (experts) for each token, so active size is far below total size. |
| Mux | Combining a video track and an audio track into one file without re-encoding them. |
| NTFS ACL / ACE | The permission list on a file or folder (ACL) and one entry in it (ACE), which allows or denies an account. |
| Phoneme | One sound unit of a language, such as the "sh" in "ship". |
| Pid | Process id: the number Windows gives a running process. Windows reuses them. |
| Pinning (department) | Keeping the department the router chose for the rest of a chat, unless the owner switches with `@`. |
| Pipe function | An Open WebUI plug-in that appears as a model and can forward each request to another model. |
| Prefill | Reading the prompt before the first answer token; fast because it processes many tokens at once. |
| Privacy boundary | The line inside which data may be processed; only private deployments are inside it. |
| Privacy gate | The planned local service that classifies requests and refuses sensitive data before it can leave. Not built yet. |
| Profile A / profile B | Claude Code on the owner's subscription (A) or pointed at the local gateway (B). |
| Protective DNS | A name resolver that refuses to answer for known-bad sites, for every app on the PC. |
| Quantization | Storing weights with fewer bits (for example about 4 instead of 16) so a model fits in less memory. |
| Real-time factor | Seconds of speech made per second of computing; above 1 is faster than playback. |
| Recall / precision | Of all sensitive items, the share the detector caught (recall); of all items it flagged, the share that were sensitive (precision). |
| Request catcher | A site that logs every request sent to it; a hidden instruction can make a model send data there. |
| Router (complexity router) | Gateway logic that picks a tier for each request; here a fast heuristic, no model call. |
| Skill | A folder with a `SKILL.md` that gives an agent instructions and resources for one kind of task. |
| Smart App Control | A Windows feature that blocks unsigned or unknown programs and modules by reputation. |
| Span / trace | One timed step of a request (span) and the record of a whole request (trace). |
| STT / TTS | Speech to text (dictation) and text to speech (reading answers aloud). |
| Tier | A level of model capability in a department's router (for example `local-small`, `local-primary`). |
| Token | A small piece of text a model reads or writes; prices and speeds are counted in tokens. |
| Tool call | A structured request from the model to run a function, whose result is sent back for the next turn. |
| ttk / theme / style | Tk's themed widgets; a theme holds styles, and a style says how one kind of widget is drawn. |
| Unified memory | One memory shared by CPU and GPU (DGX Spark, Ryzen AI Max, Apple silicon): large, but slower than a desktop card's VRAM. |
| V2A (video to audio) | A model that watches finished video frames and makes matching sound. |
| VAE | The part of a media model that compresses pixels or sound into a latent and decodes it back. |
| Vision-language model | A model that reads images as well as text; Qwen 3.5 is one. |
| Vocoder | The last stage of a speech model, which turns a predicted sound picture into a waveform. |
| VRAM | The GPU's own memory; fast, but small (12 GB on the reference machine). |
