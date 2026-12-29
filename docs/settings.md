# Settings

Set these environment variables before you start the app, for example `INTERVIEW_PORT=9000 uv run --locked python -m robin`. A switch is on by default. Set it to `0` to turn it off.

## App

| Variable | Default | What it does |
|---|---|---|
| `INTERVIEW_PORT` | `8765` | Port of the app |
| `EMPLOYER_PORT` | `8766` | Port of the employer room |
| `INTERVIEW_MODELS` | private data folder | Where the models are |
| `INTERVIEW_WEB_SEARCH` | on | Search for interview reports |
| `INTERVIEW_JOB_LINK` | on | Fill the job form from a link |
| `INTERVIEW_AI_PLANS` | on | Write new questions. Off keeps saved interviews |
| `INTERVIEW_PROGRESS` | on | Show the steps while Robin writes questions |

## Rooms

| Variable | Default | What it does |
|---|---|---|
| `INTERVIEW_ROOM` | on | The interview room. The written pages also work without it |
| `INTERVIEW_TALK` | on | Talk to Robin |
| `INTERVIEW_TIMED_ROOM` | on | Timed sessions, live captions and saved-room controls |
| `INTERVIEW_PACING` | on | Drop an extra follow-up when time runs short |
| `INTERVIEW_WORK_SAMPLES` | on | New practice exercises. Approved employer tasks then use a plain answer box |
| `INTERVIEW_TECHNICAL_ROUNDS` | on | Coding and system design for new rounds |
| `INTERVIEW_FULL_PHASES` | on | All phases in coding and system design rounds |
| `INTERVIEW_COACH` | on | The daily plan, the practice memory and the next round after an interview |
| `INTERVIEW_GROUP` | on | Group interviews |
| `INTERVIEW_SHARED_WORK` | on | Robin asks while you work, and the drawing board |
| `INTERVIEW_HOW_YOU_SPEAK` | on | Speed, pauses and unsure words in the report |
| `INTERVIEW_LOOK` | on | Offer the camera check. It still starts only when you tick it |
| `INTERVIEW_LOOK_PYTHON`, `INTERVIEW_LOOK_MODEL` | face program folder | The Python and the model file of the camera reader |
| `INTERVIEW_CALL_TOOLS` | on | Microphone and speaker tests before the call |
| `INTERVIEW_DIALOGUE` | on | Live dialogue. Off uses prepared follow-ups |

## Turns and microphone

| Variable | Default | What it does |
|---|---|---|
| `INTERVIEW_HANDS_FREE` | on | Hands-free calls |
| `INTERVIEW_OPEN_MIC` | on | Speak at any time. Off: speak only after Robin |
| `INTERVIEW_YOUR_VOICE` | on | Learn your voice and ignore other people |
| `INTERVIEW_FAST_TURNS` | on | Shorter waits. Off uses the older pause length, video wait and model wait |
| `INTERVIEW_TURN_END` | on | Judge from the voice if you finished |
| `INTERVIEW_TURN_MODEL` | Smart Turn v3.2 | File of that model |

## Hearing

| Variable | Default | What it does |
|---|---|---|
| `INTERVIEW_LIVE_READER` | `streaming` | `vosk` uses the older live words |
| `INTERVIEW_ANSWER_READER` | on | Read the full answer with Parakeet. Off uses the older Vosk and Whisper path |
| `INTERVIEW_ANSWER_MODEL` | Parakeet v2 | Folder of the answer reader |
| `INTERVIEW_GREETING_MODEL` | Parakeet v3 | Folder of the reader for short greetings. `0` uses the normal reader |
| `INTERVIEW_TOOL_WORDS` | on | The check for tool names and job names |
| `INTERVIEW_JOB_WORDS` | on | Job hints. This does not switch off the name check |
| `INTERVIEW_SPEECH_DEVICE` | `auto` | `cpu` keeps Whisper on the processor. The name check is then off |
| `INTERVIEW_FLUENT_SPEECH`, `INTERVIEW_CLEAR_SPEECH`, `INTERVIEW_WORD_RECHECK` | on | Steps of the older reader |

## Language models

| Variable | Default | What it does |
|---|---|---|
| `INTERVIEW_SPOKEN_MODEL` | on | The small model for spoken practice. Off uses the larger one |
| `INTERVIEW_SPOKEN_FILE` | Qwen3.5-2B | `spoken.gguf` uses the older Qwen2.5-1.5B model and its rules |
| `INTERVIEW_TALK_FILE` | `spoken-bolt-e2b.gguf` | Model for Talk to Robin |
| `INTERVIEW_GPU_LAYERS` | automatic | How many layers run on the graphics card |

## Voice and face

| Variable | Default | What it does |
|---|---|---|
| `INTERVIEW_VOICE` | `kokoro` | `piper` uses the older voice |
| `INTERVIEW_KOKORO_VOICE` | `af_heart` | Another installed Kokoro voice for the woman |
| `INTERVIEW_MAN` | on | Offer the man |
| `INTERVIEW_FACE` | `flashhead` | `ampixa` uses the older face. It must match the running [face program](../face/README.md) |
| `INTERVIEW_SPEAKING_AVATAR` | on | Speaking video. Off uses the older mouth animation |
| `INTERVIEW_NATURAL_MOTION` | on | Calmer face movement. Off uses the older movement |
| `INTERVIEW_FIRST_WORD_LIPS` | on | Move the lips while the video loads |
| `INTERVIEW_HUMAN_AVATAR` | on | Off shows a drawn robot |
