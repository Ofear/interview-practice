"""Write a half-precision copy of the face decoder. The GPU runs it about twice as fast."""
from pathlib import Path
import sys

import onnx
from onnxruntime.transformers.float16 import convert_float_to_float16

target = Path(__file__).resolve().parents[1] / "robin-decoder-fp16.onnx"
onnx.save(convert_float_to_float16(onnx.load(sys.argv[1]), keep_io_types=True), str(target))
print(target.name, target.stat().st_size)
