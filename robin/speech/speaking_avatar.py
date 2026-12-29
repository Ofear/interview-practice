"""Use Robin's own voice and a private, optional face renderer."""
import hashlib
import http.client
import os
from pathlib import Path

from flask import Response, current_app, request

from robin.figures import FIGURES, voice_of
from robin.interview.coaching import FOCUS
from robin.language_model import LocalConnection
from robin.speech.voice import uses_kokoro

WELCOME = "Hi, I’m Robin, your AI interviewer. Say hello when you are ready."
TURN_TYPE = "application/vnd.robin.turn"
FIXED_CLIPS = {WELCOME: Path("welcome.webm")}
for line, _ in FOCUS.values():
    FIXED_CLIPS[line] = Path("followups") / (hashlib.sha256(line.encode()).hexdigest() + ".webm")


def voice_seconds(wav):
    """Length of a PCM WAV from its header byte rate (bytes 28-31)."""
    byte_rate = int.from_bytes(wav[28:32], "little")
    return len(wav) / byte_rate if byte_rate else 0


def render_face(wav, logger, natural=False, face="ampixa", figure="woman"):
    root = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    # The face renders at about real time, so a long line needs a longer wait.
    connection = LocalConnection(root / "robin-speaking.sock", timeout=45 + voice_seconds(wav))
    try:
        headers = {"Content-Type": "audio/wav"}
        if natural:
            headers["X-Robin-Motion"] = "natural"
        if figure != "woman":
            headers["X-Robin-Figure"] = figure
        connection.request("POST", "/speak", wav, headers)
        response = connection.getresponse()
        if response.status == 200:
            if response.getheader("X-Robin-Face", "ampixa") != face:
                logger.info("The running face service does not match INTERVIEW_FACE. Using voice.")
                return b""
            if figure != "woman" and response.getheader("X-Robin-Figure") != figure:
                logger.info("The face service cannot show this look. Using voice.")
                return b""
            return response.read()
    except (OSError, http.client.HTTPException):
        logger.info("Speaking face unavailable. Using voice.")
    finally:
        connection.close()
    return b""


def interviewer_speech(speech, text, figure="woman", voice=None):
    if voice:  # A person without a face, in a group interview.
        return Response(speech.speak(text, voice), mimetype="audio/wav", headers={"Cache-Control": "no-store"})
    accept = request.headers.get("Accept")
    fast = accept == TURN_TYPE and current_app.config["FAST_TURNS"]
    video = current_app.config["SPEAKING_AVATAR"] and current_app.config["HUMAN_AVATAR"]
    natural = current_app.config["NATURAL_MOTION"]
    face = current_app.config["FACE"]
    wants_video = video and (fast or accept == "video/webm")
    if wants_video and text in FIXED_CLIPS:
        folder = Path(current_app.static_folder) / FIGURES[figure]["folder"]
        clip = folder / FIXED_CLIPS[text]
        new_face = folder / "flashhead" / FIXED_CLIPS[text]
        if current_app.config["FACE"] == "flashhead" and new_face.is_file():
            clip = new_face
        elif natural:
            tuned = folder / "natural" / FIXED_CLIPS[text]
            if tuned.is_file():
                clip = tuned
        if uses_kokoro():
            # The stock clips above hold the old voice. Use the Kokoro clips, or make this line now.
            clip = folder / "kokoro" / FIXED_CLIPS[text]
            if face != "flashhead":
                clip = clip.with_name("missing")
        if clip.is_file():
            return Response(clip.read_bytes(), mimetype="video/webm")

    # The woman's voice can come from a setting, so Speech picks it.
    wav = speech.speak(text) if figure == "woman" else speech.speak(text, voice_of(figure))
    headers = {"Cache-Control": "no-store"}
    if wants_video:
        logger = current_app.logger
        if fast:
            # The client can decode the complete WAV before the worker starts the matching video.
            def parts():
                yield wav
                yield render_face(wav, logger, natural, face, figure)
            headers["X-Robin-Audio-Bytes"] = str(len(wav))
            return Response(parts(), mimetype=TURN_TYPE, headers=headers)
        clip = render_face(wav, logger, natural, face, figure)
        if clip:
            return Response(clip, mimetype="video/webm", headers=headers)
    return Response(wav, mimetype="audio/wav", headers=headers)
