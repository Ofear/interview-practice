# Voice and models

Everything here runs on your computer. Install the models once:

```sh
uv run --locked python -m robin.setup_models
```

Allow about 12 GB, plus 1 GB to unpack the downloads. Each download is checked against a pinned SHA-256 digest before it is installed. The larger download can resume after a connection error. The files go to `avatar-interview/models` in your private data folder. `INTERVIEW_MODELS` can point to another folder.

## How Robin hears

1. **Live words.** NVIDIA's streaming Nemotron model shows early words while you speak.
2. **The end of your turn.** Smart Turn judges from the voice if you finished the sentence.
3. **The full answer.** Parakeet v2 reads it again. For a long hands-free answer, the room checks the first part while you keep talking. If live words fail, it reads that part again from the audio in this tab. The optional v3 reader handles short greetings.
4. **Names.** A small Whisper model checks the same audio for common tool names (like Jest or Grafana), the job's own names, and the words you save under **Names Robin should hear** on the job page. It fixes only a name Parakeet missed, and only where it hears a word spelled almost the same at that place. A long answer waits up to 3 seconds for this check, a short part 1 second.
5. **Job terms.** The room checks spelling against the job terms. Clear the job terms to switch this off.
6. **Who speaks.** A small voice model compares each piece of sound with your voice.

The name check needs a graphics card. Set `LD_LIBRARY_PATH` to the folder with the CUDA 12 and cuDNN 9 libraries before you start the app. Without them the check stays off and the log says why, because on a processor it comes too late.

If the answer reader is off or missing, the older Vosk and Whisper path reads the answer.

## How Robin thinks

- A small Qwen3.5-2B model writes the replies in spoken practice. It can prepare a reply while you pause, and new speech cancels the draft.
- Olmo 3 7B writes the questions, handles typed practice and compares two attempts at the same question.
- If the models are unavailable, short prepared prompts take over.

The models run in llama.cpp. The app talks to it through a private Unix socket.

## How Robin speaks

Robin speaks with the Kokoro voice: `af_heart` for the woman and `am_michael` for the man. In a group interview, `bf_emma` is the third person. The room prepares the next planned question in the tab. Her mouth follows the sound at the output device.

The moving face comes from a [separate program](../face/README.md). A matching video can take over at the current word with its sound off. If the video stays unavailable, the portrait speaks for the whole question.

## Sources and licenses

| Model or engine | Used for | License |
|---|---|---|
| [Qwen3.5-2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF) | Spoken replies | Apache 2.0 |
| [Olmo 3 7B Instruct](https://huggingface.co/allenai/Olmo-3-7B-Instruct) ([quantized file](https://huggingface.co/bartowski/allenai_Olmo-3-7B-Instruct-GGUF)) | Questions, typed practice, comparisons | See the model page |
| [Qwen2.5-1.5B Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) | Older spoken replies | Apache 2.0 |
| [SmolLM2-360M Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct-GGUF) | Choosing prepared follow-ups | Apache 2.0 |
| [llama.cpp b12893](https://github.com/ggml-org/llama.cpp/releases/tag/b12893) | Runs the language models | See the project page |
| [Kokoro-82M](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX) | Robin's voices | Apache 2.0 |
| [Piper](https://github.com/OHF-Voice/piper1-gpl) with the [LJSpeech voice](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/medium/MODEL_CARD) | Older voice, word sounds | GPL-3.0-or-later (engine) |
| [Nemotron streaming speech](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) | Live words | NVIDIA Open Model License |
| [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) and [v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | The full answer, short greetings | CC BY 4.0 |
| [Distil-Whisper large-v3](https://huggingface.co/Systran/faster-distil-whisper-large-v3) and [Whisper small.en](https://huggingface.co/Systran/faster-whisper-small.en) with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | Name and word checks | MIT |
| [Vosk small US English](https://alphacephei.com/vosk/models) | Older live words | See the model page |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Runs the speech readers | See the project page |
| [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) (optional) | Where you look | Apache 2.0 |
| [WeSpeaker ResNet34](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) | Who speaks | CC BY 4.0 |

The model hosts and publishers provide the binaries and their own notices.

## Optional models

The setup does not download these two. Save them in the models folder yourself.

| Model | Save as | What it adds |
|---|---|---|
| [Smart Turn v3.2](https://huggingface.co/pipecat-ai/smart-turn-v3/blob/main/smart-turn-v3.2-cpu.onnx) | `smart-turn-v3/smart-turn-v3.2-cpu.onnx` | Robin judges from your voice if you finished |
| [NVIDIA Nemotron 3.5 Bolt E2B](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E2B-2GB/blob/main/Nemotron-3.5-Bolt-E2B-Q4_K_M.gguf) (4.1 GB, OpenMDW 1.1) | `spoken-bolt-e2b.gguf` | Its own model for **Talk to Robin** |
