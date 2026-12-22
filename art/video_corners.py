"""Use sound timings to add horizontal lip motion to Robin's rendered frames."""
import re
import struct
import subprocess
import threading

import cv2
import numpy as np

from lip_corners import POSE_WIDTH, ROUND, move_corners, soften_corner_shadows
from oral_motion import LIP_TOP, LIP_BOTTOM, articulate, load_mouth, use_closed_lips


def mouth_pose(shape, jaw):
    if shape == 3:
        return (0., 0., 0.)
    if shape == 1:
        return (POSE_WIDTH[shape], .025 + .08*jaw, 0.)
    if shape == 2:
        return (POSE_WIDTH[shape], .17 + .10*jaw, .96)
    return (0., .025 + .27*jaw, .10)


def wav_poses(wav):
    pos = 12
    best = []
    best_rank = 0
    formats = {b"rbvs": (1, "<IB"), b"rbm2": (2, "<IBB"), b"rbm3": (3, "<IBBB")}
    while pos + 8 <= len(wav):
        tag, size = struct.unpack_from("<4sI", wav, pos)
        start = pos + 8
        if start + size > len(wav):
            break
        if tag in formats:
            rank, fmt = formats[tag]
            if rank > best_rank and size and size % struct.calcsize(fmt) == 0:
                poses = []
                for ms, shape, *detail in struct.iter_unpack(fmt, memoryview(wav)[start:start+size]):
                    if shape < len(POSE_WIDTH):
                        width, gap, teeth = mouth_pose(shape, min(100,detail[0])/100 if detail else .55)
                        if len(detail) == 2:
                            teeth = min(100,detail[1])/100
                        poses.append((ms / 1000, width, gap, teeth))
                if poses:
                    best_rank, best = rank, poses
        pos = start + size + size % 2
    return lip_contacts(best)


def recording_poses(path, text, ffmpeg):
    """Align a stock recording to its script when it has no embedded Piper timings."""
    from pocketsphinx import Decoder

    words = re.findall(r"[a-z]+(?:'[a-z]+)*", text.lower().replace("’", "'"))
    decoder = Decoder(lm=None, loglevel="ERROR")
    if not words or any(not decoder.lookup_word(word) for word in words):
        return []
    samples = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(path), "-map", "0:a:0",
                                       "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], timeout=15)
    decoder.set_align_text(" ".join(words))
    for second_pass in (False, True):
        if second_pass:
            decoder.set_alignment()
        decoder.start_utt()
        decoder.process_raw(samples, full_utt=True)
        decoder.end_utt()
    cues = []
    contacts = set()
    for word in decoder.get_alignment():
        for phone in word:
            name = phone.name
            if name in ("SIL", "P", "B", "M"):
                shape, jaw = 3, 0.
            elif name in ("W", "UW", "UH", "OW", "AO", "ER", "R"):
                shape, jaw = 1, .45
            elif name in ("IY", "IH", "EY", "EH", "Y", "S", "Z", "F", "V", "TH", "DH"):
                shape, jaw = 2, .36
            elif name in ("AY", "AA", "AE", "AH", "AW", "OY"):
                shape, jaw = 0, .94
            else:
                shape, jaw = 0, .28
            start = phone.start / 100
            # A speaker opens the lips just before sound starts after a rest.
            if cues and cues[-1][2] == 0 and shape != 3 and start-cues[-1][0] > .18:
                start -= .10
            if name in ("B", "P", "M"):
                contacts.add(start)
            if name in ("DH", "TH", "F", "V"):
                width, gap, _ = mouth_pose(2, .22)
                teeth = .42
            else:
                width, gap, teeth = mouth_pose(shape, jaw)
            cues.append((start, width, gap, teeth))
    return lip_contacts(cues, contacts)


def lip_contacts(cues, contacts=None):
    """A brief closure between sounds begins before the audible stop is released."""
    adjusted = []
    last_release = 0.
    open_start = 0.
    for i, cue in enumerate(cues):
        start = cue[0]
        if i and i + 1 < len(cues) and cue[2] == 0 and cues[i-1][2] > 0:
            release = cues[i+1][0]
            is_contact = start in contacts if contacts is not None else release-start <= .12
            if cues[i+1][2] > 0 and release > start and is_contact:
                start = max(open_start + min(.025, (start-open_start)/2), start - .027)
                while adjusted and adjusted[-1][0] >= start:
                    adjusted.pop()
                next_end = cues[i+2][0] if i+2 < len(cues) else release + .1
                last_release = release + min(.060, (next_end-release)/3)
        elif cue[2] > 0:
            start = max(start, last_release)
            if not i or cues[i-1][2] == 0:
                open_start = start
        adjusted.append((start, *cue[1:]))
    return adjusted


def corner_track(cues, frames, fps):
    positions, widths = np.array(cues).T
    times = np.arange(frames) / fps
    # Ease into the next sound on both sides of its boundary, including consonant closures.
    offsets = np.arange(-3, 4) / 100
    lookup = np.searchsorted(positions, times[:, None] + offsets, side="right") - 1
    values = np.where(lookup >= 0, widths[lookup.clip(min=0)], 0)
    return np.average(values, axis=1, weights=(1, 2, 3, 4, 3, 2, 1))


def encode_with_corners(clip, output, cues, detector, ffmpeg, codec, timeout_seconds=30, video=None):
    video = video or cv2.VideoCapture(str(clip))
    try:
        if not video.isOpened():
            raise OSError("Cannot open rendered face")
        fps = video.get(cv2.CAP_PROP_FPS)
        count = int(video.get(cv2.CAP_PROP_FRAME_COUNT))
        w, h = (int(video.get(key)) for key in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
        if fps <= 0 or count <= 0:
            raise OSError("Rendered face has no video frames")
        # The video model already supplies part of the sideways movement.
        times, width, gap, teeth = np.asarray(cues).T
        widths = corner_track(list(zip(times, width)), count, fps)
        # The model also widens its lips. Let a rounded sound carry into the next vowel.
        previous = 0.
        for i, current_width in enumerate(widths):
            if previous < 0 and current_width > previous:
                current_width -= (current_width-previous)*.38
            widths[i] = current_width
            previous = current_width
        widths *= np.where(widths > 0, .66, .85)
        gaps = corner_track(list(zip(times, gap)), count, fps)
        exposure = corner_track(list(zip(times, teeth)), count, fps)
        # Ease toward a contact, but keep both lips together while the closure is held.
        active = np.searchsorted(times, np.arange(count) / fps, side="right") - 1
        closed = (active < 0) | (gap[active.clip(min=0)] == 0)
        # A short lip contact can lead straight into an open vowel with the teeth still covered.
        release = np.zeros(len(times), dtype=bool)
        release[2:] = ((gap[:-2] > 0) & (gap[1:-1] == 0) & (gap[2:] > 0)
                       & (times[2:] - times[1:-1] <= .20) & (width[2:] == 0) & (teeth[2:] <= .15))
        covered = (active >= 0) & release[active.clip(min=0)]
        # The jaw already approaches the next smaller opening during the covered vowel.
        frame_times = np.arange(count)/fps
        ids = active[covered]
        following = np.minimum(ids+1, len(times)-1)
        span = np.maximum(1/fps, times[following]-times[ids])
        progress = (frame_times[covered]-times[ids])/span
        ease = np.clip((progress-.24)/.55, 0, 1)
        target = gap[ids] + np.minimum(0, gap[following]-gap[ids])*ease**2*(3-2*ease)
        gaps[covered] = np.minimum(gaps[covered],target)
        gaps[closed] = 0
        exposure[closed] = 0
        texture = load_mouth()
        command = [ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                   "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-i", str(clip), "-map", "0:v:0",
                   "-map", "1:a:0", *codec, str(output)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            # A full input pipe can block before wait(). Kill the child at the deadline.
            deadline = threading.Timer(timeout_seconds, encoder.kill)
            deadline.start()
            roof_offset = None
            resting_lips = None
            try:
                for amount, gap, teeth, conceal in zip(widths, gaps, exposure, covered):
                    ok, frame = video.read()
                    if not ok:
                        raise OSError("Rendered face ended early")
                    mesh = detector.mesh(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                    if mesh is not None:
                        points = mesh[:,:2] * [w,h]
                        rounding = max(0., amount / (.85*ROUND))
                        eye_axis = points[263] - points[33]
                        down = np.array([-eye_axis[1], eye_axis[0]])
                        if roof_offset is None:
                            relative = points[13] - points[2]
                            roof_offset = np.array([relative @ eye_axis, relative @ down]) / (eye_axis @ eye_axis)
                            roof_offset[1] -= .018
                        roof_y = points[2,1] + roof_offset[0]*eye_axis[1] + roof_offset[1]*down[1]
                        corners = points[[61,291]]
                        inner_gap = np.linalg.norm(points[14]-points[13])
                        if resting_lips is None and gap == 0 and inner_gap < .03*np.linalg.norm(corners[1]-corners[0]):
                            resting_lips = (frame.copy(), corners.copy())
                        articulate(frame, points[LIP_TOP], points[LIP_BOTTOM], gap, teeth, rounding, texture, roof_y, conceal)
                        if gap == 0 and resting_lips is not None:
                            use_closed_lips(frame, corners, *resting_lips)
                        move_corners(frame, points[61], points[291], amount)
                        soften_corner_shadows(frame, points[61], points[291])
                    encoder.stdin.write(frame.tobytes())
                encoder.stdin.close()
                if encoder.wait():
                    raise OSError("Cannot encode mouth movement")
            finally:
                if encoder.poll() is None:
                    encoder.kill()
                deadline.cancel()
    finally:
        video.release()
