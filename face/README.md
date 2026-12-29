# Robin's face

This folder holds the program that makes Robin's moving face, and the tools that built her pictures. The app works without it.

| Path | What it is |
|---|---|
| `flashhead_server.py` | The face program (default). [Set it up](#the-face-program) |
| `ampixa_server.py`, `fast_face.py` | The older face program |
| `lip_corners.py`, `oral_motion.py`, `video_corners.py` | Mouth shapes for the older face |
| `look_reader.py` | [The camera reader](#the-camera-reader): where you look while you answer |
| `tools/` | Scripts that build the pictures and films |
| `portraits/` | The source portraits, their prompts and the mouth texture |
| `tests/` | Tests for the face programs |

Robin is a fictional interviewer. The source portraits in `portraits/` were generated locally with [Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) (Apache 2.0). The idle loop and the older mouth animation use a Blender character created with MakeHuman MPFB. TalkingHead dedicates this specific character to CC0. [Pinned character notice](https://github.com/met4citizen/TalkingHead/blob/1563de184c19b310de4b636664d5835e2c74dbba/README.md) · [Original motion rig](https://github.com/met4citizen/TalkingHead/blob/1563de184c19b310de4b636664d5835e2c74dbba/avatars/mpfb.glb)

[LivePortrait's human core models](https://huggingface.co/KwaiVGI/LivePortrait/tree/82a4fa6735ca58432b6ce39301b4b9ee066dea47/liveportrait) transfer the movement to the generated portrait. The art build uses fixed crop boxes. It does not download or run face detectors. The core software and weights are MIT-licensed. [Upstream license and exclusions](https://github.com/KwaiVGI/LivePortrait/blob/9b294b3d0536135442ea73cb01e6cb3ca7029dd3/LICENSE)

The finished portrait, animation and stills are released under [CC0](https://creativecommons.org/publicdomain/zero/1.0/). The app scripts use the project MIT license. Both call rooms serve the finished artwork locally. No camera image from a caller is used to build Robin.

## The face program

`flashhead_server.py` renders [SoulX-FlashHead Lite](https://huggingface.co/Soul-AILab/SoulX-FlashHead-1_3B) (weights Apache-2.0; the Lite VAE is LTX-Video 0.9 under Open-RAIL-M) from `portraits/robin-source.webp`, puts the 512 × 512 face back into the 960 × 576 photo with soft side edges, and returns VP9 WebM. Each clip starts again from the still photo. The worker renders one silent second at start, because the first piece builds GPU kernels. It needs about 5 GB of GPU memory.

```sh
fh="$HOME/.local/share/avatar-interview/flashhead"
git clone https://github.com/Soul-AILab/SoulX-FlashHead.git "$fh/code"
uv venv --python 3.10 "$fh/venv"
uv pip install --python "$fh/venv/bin/python" torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu128
uv pip install --python "$fh/venv/bin/python" diffusers==0.36.0 transformers==4.57.3 xfuser==0.4.5 einops imageio imageio-ffmpeg librosa loguru pyloudnorm safetensors pyyaml easydict ftfy accelerate 'mediapipe>=0.10.9,<0.10.22' opencv-python-headless scikit-image tqdm
hf download Soul-AILab/SoulX-FlashHead-1_3B --local-dir "$fh/models/SoulX-FlashHead-1_3B" --include 'Model_Lite/*' 'VAE_LTX/*' config.json model_index.json
hf download facebook/wav2vec2-base-960h --local-dir "$fh/models/wav2vec2-base-960h" --include '*.json' '*.txt' model.safetensors
robin="$PWD"
(cd "$fh/code" && PYTHONPATH=. "$fh/venv/bin/python" "$robin/face/flashhead_server.py")
```

You can run it as a systemd user service, for example `robin-speaking-flashhead.service` with `Conflicts=robin-speaking-avatar.service`, so only one face runs. The app can also use six ready clips with a fixed line. Build them with Robin's voice: `python face/tools/make_followup_videos.py --kokoro`. The public repo does not include any ready clips. If you have the older clips, you can rebuild them with this face and keep their voice: `python face/tools/make_followup_videos.py --flashhead` (writes `robin/static/robin/flashhead/`).

The two switches must match: `INTERVIEW_FACE` picks the stock clips, and the running service picks the face for new lines. If a FlashHead stock clip is missing, the room plays the Ampixa clip for that line. The FlashHead worker answers with `X-Robin-Face: flashhead`; the `--flashhead` rebuild stops when that header is missing, so it never writes Ampixa clips into the FlashHead folder.

Switch back to the Ampixa face: set `INTERVIEW_FACE=ampixa` on the room services, then run `systemctl --user disable robin-speaking-flashhead.service` and `systemctl --user enable --now robin-speaking-avatar.service` (starting one face service stops the other).

## The older face program

The older player uses [Ampixa Talkinghead](https://github.com/Ampixa/talkinghead/tree/973b8d41c6bdc8f464608cd76da53d8da4c2dbbe). The welcome and five fixed follow-ups can use prebuilt WebM clips in `robin/static/robin/`. The public repo does not include them. To rebuild the follow-up clips, run `python face/tools/make_followup_videos.py` with the installed voice and worker.

New questions use the same source photo and the exact Piper audio for that turn. The browser can prepare one upcoming question in memory.

On an unprepared question, it plays the WAV as soon as it arrives. The portrait uses the same WAV’s mouth shapes and sound level from the first word. A late video takes over silently when it has a frame to show at the current position. A clip that arrives after the question ends is discarded.

If the worker is busy or offline, the local portrait keeps speaking with the original sound. Stop ends playback right away. A render already in progress can finish in the background. With reduced motion enabled the room uses the still portrait. Private render files are removed after each request.

The worker needs Linux, FFmpeg with VP9 and Opus, Python 3.11, and a private user runtime directory. Run these commands from the main folder of the project to set up the separate worker environment. The GPU route needs compatible CUDA 12 and cuDNN 9 libraries on its loader path. The app and worker run as the same local user.

```sh
assets="$HOME/.local/share/avatar-interview/ampixa"
mkdir -p "$assets"
uv venv --python 3.11 "$assets/venv"
uv pip install --python "$assets/venv/bin/python" 'git+https://github.com/Ampixa/talkinghead.git@973b8d41c6bdc8f464608cd76da53d8da4c2dbbe'
uv pip install --python "$assets/venv/bin/python" pocketsphinx==5.1.0
uv pip install --target "$assets/ort-cuda" --no-deps onnxruntime-gpu==1.23.2
"$assets/venv/bin/hf" download ampixa/talkinghead --revision 4b65dd2b5df7c69264302a086d09dd999f26a185 --include 'web/*.onnx' common/defaults.json common/defaults.npz common/face_landmarker.task --local-dir "$assets/weights"
PULSE_SERVER="unix:$XDG_RUNTIME_DIR/pulse/native" PYTHONPATH="$assets/ort-cuda" AMPIXA_TH_WEIGHTS="$assets/weights" "$assets/venv/bin/python" face/ampixa_server.py
```

You can run it as a systemd user service, for example `robin-speaking-avatar.service`, with the GPU libraries on its loader path. The socket is `$XDG_RUNTIME_DIR/robin-speaking.sock`.

For the fast player, the authorized speech route returns either a ready WebM or a stream with an `X-Robin-Audio-Bytes` length. That many prefix bytes are one complete WAV. Remaining bytes, if any, are the matching WebM. There is no server cache of candidate turns. Audio-only clients still receive WAV.

Switch off the video path with `INTERVIEW_SPEAKING_AVATAR=0` on either room.

With the `onnx-cuda` renderer and sound timings, the worker sends frames from the GPU straight to the mouth step and the encoder. It uses `robin-decoder-fp16.onnx` when that file is present. Rebuild it with `python face/tools/build_fast_decoder.py "$assets/weights/web/decoder.onnx"` in a Python that has `onnx` and `onnxruntime`. Set `ROBIN_FAST_RENDER=0` on the worker for the older file-based render.

If the worker is busy during a stock rebuild, the build waits and tries that clip again.

The optional [model files at the tested revision](https://huggingface.co/ampixa/talkinghead/blob/4b65dd2b5df7c69264302a086d09dd999f26a185/README.md) list Apache 2.0. The models and library retain their [upstream notices](https://github.com/Ampixa/talkinghead/blob/973b8d41c6bdc8f464608cd76da53d8da4c2dbbe/NOTICE).

## The camera reader

`look_reader.py` reads one small camera picture and answers with two numbers: how far you look to the side and down. The app starts it only when you tick **Tell me where I look while I answer**, and stops it after five quiet minutes. It uses the Python and the `face_landmarker.task` file of the older face program. For the camera check alone, install only these:

```sh
assets="$HOME/.local/share/avatar-interview/ampixa"
uv venv --python 3.11 "$assets/venv"
uv pip install --python "$assets/venv/bin/python" mediapipe opencv-python-headless
mkdir -p "$assets/weights/common"
curl -L -o "$assets/weights/common/face_landmarker.task" https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
```

MediaPipe tries to send usage numbers to Google. So the app starts the reader with [Bubblewrap](https://github.com/containers/bubblewrap), without a network and without write access. Without Bubblewrap the option is not offered.

`INTERVIEW_LOOK_PYTHON` and `INTERVIEW_LOOK_MODEL` can point to other places.

## The man

Robin has a second look, a man. His files are in `robin/static/robin/man` and `face/portraits/robin-man-source.webp`. He uses the same call page, the same face worker and Kokoro's `am_michael` voice. The page offers him only when his film and his voice are on the computer.

His portrait is also a made-up person. The prompt is in `portraits/robin-man-prompt.txt`, with the same picture model as above (1152 × 704, seed 42, eight steps, CFG 1). His face is moved to the same place as Robin's, because the mouth poses use fixed places. His idle film copies the movements of Robin's film:

```sh
py="$HOME/.local/share/avatar-interview/ampixa/venv/bin/python"
"$py" face/tools/align_portrait.py face/portraits/robin-source.webp /tmp/man.png face/portraits/robin-man-source.webp
"$py" face/tools/animate_from_film.py robin/static/robin/robin.webm face/portraits/robin-source.webp face/portraits/robin-man-source.webp /tmp/man-frames
"$py" face/tools/pack_robin.py /tmp/man-frames robin/static/robin/man
"$py" face/tools/build_speech_poses.py robin/static/robin/man
systemctl --user restart robin-speaking-flashhead.service
python face/tools/make_followup_videos.py --kokoro --figure man
```

## Tests

Run them in this folder with the Python of the older face program. It has all the packages:

```sh
cd face
"$HOME/.local/share/avatar-interview/ampixa/venv/bin/python" -m unittest discover -s tests -t .
```

With only the default face program installed, run its own tests: `"$HOME/.local/share/avatar-interview/flashhead/venv/bin/python" -m unittest tests.test_flashhead_server`.

## Source portrait

The generation prompt is in `portraits/robin-prompt.txt`. The image was made at 1024 × 640 with seed 48917, eight steps and CFG 1 using [stable-diffusion.cpp release 27c7c83](https://github.com/leejet/stable-diffusion.cpp/releases/tag/master-1166-27c7c83), the [Z-Image Turbo Q4_0 weights](https://huggingface.co/unsloth/Z-Image-Turbo-GGUF/tree/b40f712c569ecfff42f2307dcc43399ae1d71318), [Qwen3 Q4_K_M text encoder](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9) and the [VAE](https://huggingface.co/Comfy-Org/z_image_turbo/tree/6fc90a3b1b653e935a0d175e260736de25b84df5/split_files/vae). It was resized to 960 × 600 and cropped by 12 pixels above and below. Exact generation can vary across hardware. The included source WebP is the input for the animation.

The fast portrait uses four jaw openings for each lip shape. A short lip contact has a separate open-vowel pose in the right edge of the sheet.

It samples the dark part of Robin’s mouth while the upper lip covers the teeth.

The build first aligns each pose to the nostrils in that idle frame. It keeps the upper face from that frame and blends into the moving lips and jaw below the nose.

Run `python face/tools/build_speech_poses.py` with NumPy, OpenCV and FFmpeg after changing the idle film. The room reads the sound timings in Robin’s WAV and uses softer movements for consonants.

Set `INTERVIEW_NATURAL_MOTION=0` to use the original portrait in either room. The same switch selects calmer expressions and smaller head turns in full-face videos. Rebuild their six stock clips with `python face/tools/make_followup_videos.py --natural`. The build keeps the original voice track.

The quick portrait shows a spread mouth on quiet teeth-bearing sounds. New Piper recordings with a dental contact carry an optional `rbm3` chunk with tooth exposure. The room and worker use partial exposure for TH, DH, F and V. The original jaw and classic timing chunks remain readable.

The video worker uses the timed open, spread, round and closed poses to move the upper and lower lips. Its small mouth texture comes from Robin’s own neutral-lit open and spread poses. It keeps the upper teeth at face scale while the lower jaw moves.

To rebuild that texture, run `python face/tools/build_mouth_palette.py` in the worker environment with the installed face landmarks.

Rounded sounds pull the lip corners in. Spread sounds move them apart. The fast player uses the prebuilt poses. The full-face worker uses the sound timings in Robin’s voice file. For stock recordings, PocketSphinx finds those timings from the known English line.

The natural portrait uses a smaller resting width and less extra stretch on its left corner. The moving and still faces lift only narrow cheek shadows outside the lips.

For a short closure the lips move before the acoustic stop. The browser starts the first word on its audio block and then follows the device output clock.

## Rebuild the artwork

The call does not need these tools. To rebuild from the included source portrait, use a checkout of LivePortrait at `9b294b3d0536135442ea73cb01e6cb3ca7029dd3`. Place only these five pinned [weight files](https://huggingface.co/KwaiVGI/LivePortrait/tree/82a4fa6735ca58432b6ce39301b4b9ee066dea47/liveportrait) in a local weights folder: appearance_feature_extractor.pth, motion_extractor.pth, warping_module.pth, spade_generator.pth, stitching_retargeting_module.pth. The animation script reads them with PyTorch's weights-only loader.

Download the linked MPFB rig. Its SHA-256 is `63c645a2a863b9972e9a9c2ed576a1de4c390b8475508e1473e69c87a3ee299c`. From the main folder of the project run:

```sh
uv run --python 3.11 --with bpy==4.3.0 --with 'numpy<2' python face/tools/render_robin.py /tmp/mpfb.glb /tmp/robin-driver
uv run --with torch --with numpy --with pillow --with pyyaml python face/tools/animate_robin.py /tmp/LivePortrait /tmp/weights face/portraits/robin-source.webp /tmp/robin-driver /tmp/robin-frames
uv run --with pillow python face/tools/pack_robin.py /tmp/robin-frames robin/static/robin
```

The packer uses an FFmpeg build with VP9 on the command path. It puts a silent moving portrait and three mouth positions into one film so all positions have the same head motion. When the full video is still loading, or the speaking-video switch is off, the browser reads mouth timings from local Piper speech. When timings are unavailable it uses the playing sound to estimate the mouth shape. The still sheet supports blocked video and reduced motion.
