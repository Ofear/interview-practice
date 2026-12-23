"""Store Piper sound timings in WAV chunks that normal audio players can skip."""
import struct
from array import array
from dataclasses import replace


def first_sound_alignment(audio, alignments):
    """Piper sometimes puts the first audible consonant in its start marker."""
    if not alignments or alignments[0].phoneme != "^":
        return alignments
    first = next((i for i, p in enumerate(alignments) if p.phoneme not in ("^", "_", " ", "ˈ", "ˌ")), None)
    if first is None:
        return alignments
    start = sum(p.num_samples for p in alignments[:first])
    samples = array("h", audio[:int(start)*2])
    onset = next((i for i, sample in enumerate(samples) if abs(sample) >= 492), None)
    if onset is None:
        return alignments
    phone = alignments[first]
    return [replace(alignments[0], num_samples=onset),
            replace(phone, num_samples=start-onset+phone.num_samples), *alignments[first+1:]]


def mouth_shape(sound):
    if sound in ("m", "b", "p", " ", "_", "^", "$", ",", ".", "!", "?"):
        return 3  # Closed lips or silence
    if sound in ("u", "ʊ", "o", "ɔ", "w", "ɒ", "ɚ", "ɝ", "ɹ", "ʃ", "ʒ", "tʃ", "dʒ"):
        return 1  # Round
    if sound in ("i", "ɪ", "e", "ɛ", "j", "s", "z", "f", "v"):
        return 2  # Wide
    return 0


def jaw_percent(sound, shape):
    if shape == 3:
        return 0
    if sound in ("a", "ɑ", "ɒ", "æ", "ʌ", "ɔ"):
        return 80
    if sound in ("ɛ", "e", "ə", "ɚ", "ɝ", "o", "ʊ", "u", "ɐ"):
        return 61
    if sound in ("i", "ɪ", "ɨ", "y"):
        return 48
    if sound in ("s", "z", "f", "v", "θ", "ð", "ʃ", "ʒ"):
        return 22
    return 35


def wav_chunk(name, body):
    return name + struct.pack("<I", len(body)) + body + bytes(len(body) % 2)


def add_mouth_cues(wav, alignments, sample_rate):
    if not alignments:
        return wav
    cues = bytearray()
    jaw = bytearray()
    teeth = bytearray()
    has_dental_contact = False
    last_teeth_pose = None
    samples = 0
    last_shape = None
    last_pose = None
    for index, item in enumerate(alignments):
        sound = item.phoneme
        if sound in ("ˈ", "ˌ") and index + 1 < len(alignments):
            sound = alignments[index+1].phoneme
        shape = last_shape if sound == "ː" and last_shape is not None else mouth_shape(sound)
        dental_contact = sound in ("θ", "ð", "f", "v")
        natural_shape = 2 if dental_contact else shape
        pose = (natural_shape, jaw_percent(sound, natural_shape))
        exposure = 42 if dental_contact else (10, 0, 96, 0)[natural_shape]
        if sound == "ː" and last_pose:
            pose = last_pose
            exposure = last_teeth_pose[2]
        elif sound == " " and last_pose and item.num_samples < sample_rate * .12:
            # Adjacent words can flow together. The sound level still closes a real quiet gap.
            pose = (last_pose[0], min(last_pose[1], 38))
            exposure = last_teeth_pose[2]
        if item.num_samples:
            at = round(1000 * samples / sample_rate)
            if shape != last_shape:
                cues.extend(struct.pack("<IB", at, shape))
                last_shape = shape
            rich_pose = (*pose, exposure)
            if rich_pose != last_teeth_pose:
                teeth.extend(struct.pack("<IBBB", at, *rich_pose))
                last_teeth_pose = rich_pose
            has_dental_contact |= dental_contact
            if pose != last_pose:
                jaw.extend(struct.pack("<IBB", at, *pose))
                last_pose = pose
        samples += item.num_samples
    if not cues:
        return wav
    chunks = wav_chunk(b"rbvs", cues)
    first = next((p.phoneme for p in alignments if p.phoneme not in ("^", "_", " ", "ˈ", "ˌ")), "")
    if first[:1] and first[0] in "aeiouɑɒæʌɔɛəɚɝʊɐɪɨy":
        chunks += wav_chunk(b"rbop", b"\x01")
    final_sound = next((p.phoneme for p in reversed(alignments)
                        if p.phoneme not in ("_", " ", "$", ".", ",", "!", "?", "ː", "ˈ", "ˌ")), "")
    if final_sound in ("b", "p", "m"):
        chunks += wav_chunk(b"rbcl", b"\x01")
    if has_dental_contact:
        chunks += wav_chunk(b"rbm3", teeth)
    chunks += wav_chunk(b"rbm2", jaw)
    return wav[:4] + struct.pack("<I", len(wav) + len(chunks) - 8) + wav[8:] + chunks
