"""Use Robin's own voice and a private, optional face renderer."""
import hashlib
import http.client
import os
from pathlib import Path

from flask import Response, current_app, request

from room_engine import FOCUS, LocalConnection

WELCOME = "Hi, I’m Robin, your AI interviewer. Say hello when you are ready."
TURN_TYPE = "application/vnd.robin.turn"
FIXED_CLIPS = {WELCOME: Path("welcome.webm")}
for line, _ in FOCUS.values():
    FIXED_CLIPS[line] = Path("followups") / (hashlib.sha256(line.encode()).hexdigest() + ".webm")


def render_face(wav, logger, natural=False):
    root = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    connection = LocalConnection(root / "robin-speaking.sock", timeout=45)
    try:
        headers = {"Content-Type": "audio/wav"}
        if natural:
            headers["X-Robin-Motion"] = "natural"
        connection.request("POST", "/speak", wav, headers)
        response = connection.getresponse()
        if response.status == 200:
            return response.read()
    except (OSError, http.client.HTTPException):
        logger.info("Speaking face unavailable. Using voice.")
    finally:
        connection.close()
    return b""


def interviewer_speech(speech, text):
    accept = request.headers.get("Accept")
    fast = accept == TURN_TYPE and current_app.config["FAST_TURNS"]
    video = current_app.config["SPEAKING_AVATAR"] and current_app.config["HUMAN_AVATAR"]
    natural = current_app.config["NATURAL_MOTION"]
    wants_video = video and (fast or accept == "video/webm")
    if wants_video and text in FIXED_CLIPS:
        clip = Path(current_app.static_folder) / "robin" / FIXED_CLIPS[text]
        if natural:
            tuned = Path(current_app.static_folder) / "robin/natural" / FIXED_CLIPS[text]
            if tuned.is_file():
                clip = tuned
        if clip.is_file():
            return Response(clip.read_bytes(), mimetype="video/webm")

    wav = speech.speak(text)
    headers = {"Cache-Control": "no-store"}
    if wants_video:
        logger = current_app.logger
        if fast:
            # The client can decode the complete WAV before the worker starts the matching video.
            def parts():
                yield wav
                yield render_face(wav, logger, natural)
            headers["X-Robin-Audio-Bytes"] = str(len(wav))
            return Response(parts(), mimetype=TURN_TYPE, headers=headers)
        clip = render_face(wav, logger, natural)
        if clip:
            return Response(clip, mimetype="video/webm", headers=headers)
    return Response(wav, mimetype="audio/wav", headers=headers)
