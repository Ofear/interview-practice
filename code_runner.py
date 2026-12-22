"""Run the candidate's code against a problem's tests in a separate process with limits."""

import glob
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TIME_LIMIT_SECONDS = 6
MEMORY_LIMIT_BYTES = 768 * 1024 * 1024
FILE_LIMIT_BYTES = 1024 * 1024
OUTPUT_LIMIT = 200_000
LONGEST_CODE = 20_000
TOO_SLOW = f"The code ran longer than {TIME_LIMIT_SECONDS} seconds. Look for an endless loop or a slow step."

PYTHON_HARNESS = r'''
import json, sys, time, traceback
cases = json.load(open("cases.json"))
space = {}
results = []
try:
    exec(compile(open("solution.py").read(), "solution.py", "exec"), space)
    function = space[sys.argv[1]]
except Exception as error:
    print(json.dumps({"error": "".join(traceback.format_exception_only(type(error), error)).strip()}))
    sys.exit(0)
for case in cases:
    started = time.perf_counter()
    try:
        got = function(*json.loads(json.dumps(case["args"])))
        results.append({"got": got, "ms": round((time.perf_counter() - started) * 1000, 1)})
    except Exception as error:
        results.append({"error": "".join(traceback.format_exception_only(type(error), error)).strip()})
print(json.dumps({"results": results}, default=repr))
'''

JS_HARNESS = r'''
const fs = require("fs");
const cases = JSON.parse(fs.readFileSync("cases.json", "utf8"));
let fn;
try {
  const source = fs.readFileSync("solution.js", "utf8");
  fn = new Function(source + "\nreturn typeof " + process.argv[2] + " === 'function' ? " + process.argv[2] + " : undefined;")();
  if (!fn) throw new Error("No function named " + process.argv[2] + " was found.");
} catch (error) {
  console.log(JSON.stringify({error: String(error)}));
  process.exit(0);
}
const results = [];
for (const item of cases) {
  const started = process.hrtime.bigint();
  try {
    const got = fn(...JSON.parse(JSON.stringify(item.args)));
    results.push({got: got === undefined ? null : got, ms: Number(process.hrtime.bigint() - started) / 1e6});
  } catch (error) {
    results.push({error: String(error)});
  }
}
console.log(JSON.stringify({results}));
'''


def node_path():
    found = shutil.which("node")
    if found:
        return found
    installed = sorted(glob.glob(os.path.expanduser("~/.local/share/fnm/node-versions/*/installation/bin/node")))
    return installed[-1] if installed else None


def languages():
    return ["python", "javascript"] if node_path() else ["python"]


def limit_cpu_and_files():
    resource.setrlimit(resource.RLIMIT_CPU, (TIME_LIMIT_SECONDS, TIME_LIMIT_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT_BYTES, FILE_LIMIT_BYTES))
    os.setsid()


def limit_python():
    limit_cpu_and_files()
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))


def command_for(language, function):
    if language == "python":
        return [sys.executable, "-I", "-S", "harness.py", function], "solution.py", PYTHON_HARNESS, limit_python
    node = node_path()
    if language != "javascript" or not node:
        raise ValueError("This language cannot run here.")
    # Node reserves a large address space, so its heap is capped instead of the address space.
    return [node, "--max-old-space-size=256", "harness.js", function], "solution.js", JS_HARNESS, limit_cpu_and_files


def same_answer(got, expected, any_order=False):
    if isinstance(got, bool) or isinstance(expected, bool):
        return got is expected
    if not any_order and isinstance(got, list) and isinstance(expected, list):
        return len(got) == len(expected) and all(same_answer(x, y) for x, y in zip(got, expected))
    if any_order and isinstance(got, list) and isinstance(expected, list):
        try:
            return sorted(map(json.dumps, got)) == sorted(map(json.dumps, expected))
        except TypeError:
            return False
    if isinstance(expected, float) and isinstance(got, (int, float)):
        return abs(got - expected) < 1e-6
    return got == expected


def isolated_command(command, folder):
    """Expose only the interpreter, system libraries and this one read-only exercise."""
    wrapper = shutil.which("bwrap")
    if not wrapper:
        raise OSError("Code tests need Bubblewrap on this computer.")
    binary = "/usr/bin/python3" if command[0] == sys.executable else "/usr/bin/node"
    source = binary if command[0] == sys.executable else str(Path(command[0]).resolve())
    return [wrapper, "--unshare-all", "--die-with-parent", "--new-session",
            "--ro-bind", "/usr/lib", "/usr/lib", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--ro-bind", "/usr/lib64", "/usr/lib64",
            "--ro-bind", source, binary, "--dir", "/tmp", "--dev", "/dev", "--proc", "/proc",
            "--ro-bind", folder, "/work", "--chdir", "/work", "--cap-drop", "ALL",
            "--", binary, *command[1:]]


def run_cases(language, code, function, cases, any_order=False):
    """Return one result per case: passed, expected, got or error, and the time in ms."""
    if not code.strip():
        return {"error": "Write some code first.", "results": []}
    if len(code) > LONGEST_CODE:
        return {"error": "The code is too long to run here.", "results": []}
    command, solution_name, harness, limits = command_for(language, function)
    with tempfile.TemporaryDirectory(prefix="robin-code-") as folder:
        Path(folder, solution_name).write_text(code)
        Path(folder, "harness" + Path(solution_name).suffix).write_text(harness)
        Path(folder, "cases.json").write_text(json.dumps([{"args":case["args"]} for case in cases]))
        try:
            with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
                done = subprocess.run(isolated_command(command, folder), cwd=folder, stdout=output, stderr=errors,
                                      stdin=subprocess.DEVNULL, timeout=TIME_LIMIT_SECONDS + 1, preexec_fn=limits,
                                      env={"PATH": "/usr/bin:/bin", "HOME": "/tmp"})
                output.seek(0)
                errors.seek(0)
                done.stdout = output.read(OUTPUT_LIMIT).decode(errors="replace")
                done.stderr = errors.read(4000).decode(errors="replace")
        except OSError:
            return {"error": "The isolated code runner is unavailable. Your code was not run.", "results": []}
        except subprocess.TimeoutExpired:
            return {"error": TOO_SLOW, "results": []}
    return read_output(done, cases, any_order)


def read_output(done, cases, any_order):
    if done.returncode < 0:
        return {"error": TOO_SLOW, "results": []}
    lines = done.stdout[-OUTPUT_LIMIT:].strip().splitlines()
    try:
        report = json.loads(lines[-1])
    except (IndexError, ValueError):
        problem = (done.stderr or "The code stopped with no result.").strip().splitlines()[-1:]
        return {"error": " ".join(problem)[:400] or "The code stopped with no result.", "results": []}
    if not isinstance(report, dict):
        return {"error":"Invalid test output.", "results":[]}
    if "error" in report:
        return {"error": str(report["error"])[:400], "results": []}
    results = []
    rows = report.get("results")
    if not isinstance(rows, list) or len(rows) != len(cases):
        return {"error":"Missing test results.", "results":[]}
    for case, outcome in zip(cases, rows):
        if not isinstance(outcome, dict) or not ({"got", "error"} & outcome.keys()):
            return {"error":"Invalid test result.", "results":[]}
        row = {"args": case["args"], "expected": case["expected"], "ms": outcome.get("ms")}
        if "error" in outcome:
            row.update(passed=False, error=str(outcome["error"])[:300])
        else:
            row.update(passed=same_answer(outcome["got"], case["expected"], any_order), got=outcome["got"])
        results.append(row)
    printed = "\n".join(lines[:-1])[-2000:]
    return {"results": results, "printed": printed}
