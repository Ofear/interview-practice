"""Says for each camera picture where the person looks. Pictures come on stdin and are never saved.

Each picture is 4 bytes of length and a JPEG. The answer is one JSON line with degrees: {"face": true, "side": 2.1, "down": 4.0}."""
import json
import sys
import types

EYE_DEGREES = 32  # The eyes at their end, added to the turn of the head.
CLOSED_EYES = .55


def eye_turn(shapes):
    """How far the eyes turn to the side and down, from -1 to 1."""
    side = (shapes["eyeLookOutLeft"] - shapes["eyeLookInLeft"] + shapes["eyeLookInRight"] - shapes["eyeLookOutRight"]) / 2
    down = (shapes["eyeLookDownLeft"] + shapes["eyeLookDownRight"] - shapes["eyeLookUpLeft"] - shapes["eyeLookUpRight"]) / 2
    return side, down


def read_look(result, head_angles):
    if not result.face_landmarks:
        return {"face": False}
    shapes = {shape.category_name: shape.score for shape in result.face_blendshapes[0]}
    if min(shapes["eyeBlinkLeft"], shapes["eyeBlinkRight"]) > CLOSED_EYES:
        return {"face": True, "closed": True}
    head_down, head_side = head_angles(result.facial_transformation_matrixes[0][:3, :3])
    eyes_side, eyes_down = eye_turn(shapes)
    # A head that turns while the eyes stay on the screen adds up to about zero.
    return {"face": True, "side": round(head_side + eyes_side * EYE_DEGREES, 1), "down": round(head_down + eyes_down * EYE_DEGREES, 1)}


def main(model_file):
    # MediaPipe also loads a sound library that opens the speakers and the microphone. Pictures do not need it.
    sys.modules["sounddevice"] = types.ModuleType("sounddevice")
    import cv2
    import mediapipe
    import numpy
    from mediapipe.tasks.python import BaseOptions, vision

    reader = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_file),
        output_face_blendshapes=True, output_facial_transformation_matrixes=True))

    def head_angles(turn):
        down, side, _ = cv2.RQDecomp3x3(turn.astype(numpy.float64))[0]
        return down, side

    print(json.dumps({"ready": True}), flush=True)
    while size := sys.stdin.buffer.read(4):
        picture = cv2.imdecode(numpy.frombuffer(sys.stdin.buffer.read(int.from_bytes(size, "big")), numpy.uint8), cv2.IMREAD_COLOR)
        if picture is None:
            look = {"face": False}
        else:
            rgb = cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)
            look = read_look(reader.detect(mediapipe.Image(image_format=mediapipe.ImageFormat.SRGB, data=rgb)), head_angles)
        print(json.dumps(look), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
