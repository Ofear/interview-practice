"""Render Robin's frames on the GPU and pass them on one by one, with no video file in between."""
import math
from pathlib import Path
import queue
import threading

import cv2
import numpy as np

FAST_DECODER = Path(__file__).with_name("robin-decoder-fp16.onnx")
DONE = object()


class LiveFrames:
    """Stands in for cv2.VideoCapture. Each step has its own thread, so the GPU networks overlap."""

    def __init__(self, jobs, steps, count, size, fps=25.):
        self.count = count
        self.details = {cv2.CAP_PROP_FPS: fps, cv2.CAP_PROP_FRAME_COUNT: count,
                        cv2.CAP_PROP_FRAME_WIDTH: size[0], cv2.CAP_PROP_FRAME_HEIGHT: size[1]}
        self.stopped = threading.Event()
        self.results = [queue.Queue(maxsize=2) for _ in steps]
        sources = [jobs, *map(self.items, self.results[:-1])]
        self.threads = [threading.Thread(target=self.work, args=part, daemon=True)
                        for part in zip(sources, steps, self.results)]
        for thread in self.threads:
            thread.start()

    def work(self, source, step, results):
        try:
            for item in source:
                if self.stopped.is_set():
                    break
                self.put(results, step(item))
        except Exception as exc:
            print(f"Face render step failed ({type(exc).__name__})", flush=True)
        finally:
            self.put(results, DONE)

    def put(self, results, item):
        while not self.stopped.is_set():
            try:
                return results.put(item, timeout=.1)
            except queue.Full:
                pass

    def take(self, results):
        while not self.stopped.is_set():
            try:
                return results.get(timeout=.1)
            except queue.Empty:
                pass
        return DONE

    def items(self, results):
        while (item := self.take(results)) is not DONE:
            yield item

    def isOpened(self):
        return True

    def get(self, key):
        return self.details[key]

    def read(self):
        frame = self.take(self.results[-1])
        return (False, None) if frame is DONE else (True, frame)

    def release(self):
        self.stopped.set()
        for thread in self.threads:
            thread.join()


class FastFace:
    def __init__(self, avatar):
        self.avatar = avatar
        self.warp = None

    def load(self):
        import onnxruntime as ort
        from ampixa_talkinghead import weights
        from ampixa_talkinghead._compositor import PutBack
        from ampixa_talkinghead.onnx_runtime import _session_options

        gpu = [("CUDAExecutionProvider", {"prefer_nhwc": "1"})]
        decoder = FAST_DECODER if FAST_DECODER.exists() else weights.path("web/decoder.onnx")
        self.decoder = ort.InferenceSession(str(decoder), _session_options(), gpu)
        self.features = ort.OrtValue.ortvalue_from_numpy(self.avatar.info["f_s_lst"][0], "cuda", 0)
        self.paste = PutBack()
        self.warp = ort.InferenceSession(str(weights.path("web/warp.onnx")), _session_options(), gpu)

    def motion(self, sound, emotion, head_motion):
        """The same steps as Avatar.speak, up to the key points of each frame."""
        import librosa
        from ampixa_talkinghead import avatar as library
        from ampixa_talkinghead.gestures import gesture_offsets
        from ampixa_talkinghead.onnx_runtime import OneStepMotion
        from ampixa_talkinghead.ops.motion_stitch import MotionStitch

        avatar, kw, info = self.avatar, self.avatar.kw, self.avatar.info
        wav, _ = librosa.load(sound, sr=library.SR)
        if len(wav) == 0:
            raise ValueError("The voice file has no sound")
        count = math.ceil(len(wav) / library.SR * library.FPS)
        library._seed(1)
        noise = np.random.default_rng(1)
        avatar._noise = lambda: noise.standard_normal((1, 80, 265), dtype=np.float32)
        if avatar._motion is None:
            avatar._motion = OneStepMotion(avatar._onnx_networks(), lambda: avatar._noise())
        moves = avatar._motion_seq(avatar._audio_features(wav, count), library._emotion(emotion, kw["emo"]))
        stitch = MotionStitch(avatar._onnx_networks().stitch)
        stitch.setup(N_d=kw["N_d"], use_d_keys=kw["use_d_keys"], relative_d=kw["relative_d"], drive_eye=kw["drive_eye"],
                     delta_eye_arr=kw["delta_eye_arr"], delta_eye_open_n=kw["delta_eye_open_n"],
                     fade_out_keys=tuple(kw["fade_out_keys"]), fade_type=kw["fade_type"],
                     flag_stitching=kw["flag_stitching"], is_image_flag=True, x_s_info=info["x_s_info_lst"][0], d0=None,
                     ch_info=kw["ch_info"], overall_ctrl_info={**kw["overall_ctrl_info"], "pose_gain": float(head_motion)})
        stitch.set_Nd(count)
        offsets = gesture_offsets([], len(moves))
        return [(stitch, info["x_s_info_lst"][0], move, offset) for move, offset in zip(moves, offsets)]

    def warp_face(self, job):
        stitch, source, move, offset = job
        points, moved = stitch(source, move, **offset)[:2]
        binding = self.warp.io_binding()
        binding.bind_ortvalue_input("f_s", self.features)
        binding.bind_cpu_input("kp_s", np.ascontiguousarray(points, dtype=np.float32))
        binding.bind_cpu_input("kp_d", np.ascontiguousarray(moved, dtype=np.float32))
        binding.bind_output("feat", "cuda", 0)
        self.warp.run_with_iobinding(binding)
        return binding.get_outputs()[0]

    def decode_face(self, warped):
        binding = self.decoder.io_binding()
        binding.bind_ortvalue_input("feat", warped)
        binding.bind_output("img", "cpu")
        self.decoder.run_with_iobinding(binding)
        face = binding.get_outputs()[0].numpy()[0]
        if not np.isfinite(face).all():
            raise RuntimeError("The face decoder gave a broken picture")
        return face

    def paste_face(self, face):
        info = self.avatar.info
        photo = self.paste(info["img_rgb_lst"][0], self.paste.to_hwc(face), info["M_c2o_lst"][0])
        return cv2.cvtColor(photo, cv2.COLOR_RGB2BGR)

    def frames(self, sound, emotion=None, head_motion=1.):
        if self.warp is None:
            self.load()
        jobs = self.motion(sound, emotion, head_motion)
        height, width = self.avatar.info["img_rgb_lst"][0].shape[:2]
        return LiveFrames(jobs, [self.warp_face, self.decode_face, self.paste_face], len(jobs), (width, height))
