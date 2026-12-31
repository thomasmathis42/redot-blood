"""Build and test redot-blood.

    python tools/dev.py dump       write api/ from the Redot 26.2 editor in REDOT_API_BIN
    python tools/dev.py generate   write the bindings from api/
    python tools/dev.py build      build the demo extension
    python tools/dev.py test       run the demo tests on every editor in REDOT_BIN

BLOOD_BIN is the Blood compiler and BLOOD_LLVM the folder holding clang and lld-link. Both fall back to PATH.
REDOT_BIN may list several editors, separated like PATH.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = ROOT / "api"
PROJECT = ROOT / "demo" / "project"
BUILD = ROOT / "build"
LOCK = json.loads((ROOT / "redot-api.lock.json").read_text(encoding="utf-8"))
QUIET = ["--headless", "--audio-driver", "Dummy"]
TIMEOUT = 90
ACCESS_VIOLATION = 3221225477
# The official 26.3 editor builds extension docs after freeing the docs database, and often crashes on exit with any
# extension that registers classes. Accepted only for this engine, and only once the import itself has finished.
DOCS_CRASH_ENGINES = ("26.3.stable.official.",)
# script, pass marker, whether the script provokes errors on purpose
SCRIPTS = [("probe", "PROBE", False), ("scene", "SCENE", False), ("resolve", "RESOLVE", False), ("trap", "TRAP", True), ("thread", "THREAD", True)]


def need(name, fallback=None):
    value = os.environ.get(name) or (shutil.which(fallback) if fallback else None)
    if not value:
        sys.exit(f"set {name}")
    return value


def run(command, cwd, env=None):
    """Run a command, stopping its whole process tree on timeout. Returns (exit code, output)."""
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        output, _ = process.communicate(timeout=TIMEOUT)
        code = process.returncode
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        else:
            process.kill()
        output, _ = process.communicate()
        code = "timeout"
    return code, output.decode("utf-8", "replace")


def check_api():
    for name, expected in LOCK["sha256"].items():
        path = API / name
        if not path.exists():
            sys.exit(f"api/{name} is missing: run the dump command")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            sys.exit(f"api/{name} is not from Redot {LOCK['engine']}")


def dump():
    API.mkdir(exist_ok=True)
    code, output = run([need("REDOT_API_BIN"), *QUIET, "--dump-extension-api", "--dump-gdextension-interface", "--quit"], API)
    if code != 0:
        sys.exit(output)
    check_api()
    print(f"api/ matches Redot {LOCK['engine']}")


def write_lookups():
    raw = json.loads((API / "extension_api.json").read_text(encoding="utf-8"))
    rows = [("utility", "-", f["name"], f["hash"]) for f in raw["utility_functions"]]
    rows += [("method", c["name"], m["name"], m["hash"]) for c in raw["classes"] for m in c.get("methods", []) if not m.get("is_virtual")]
    text = "\n".join("\t".join(map(str, row)) for row in rows) + "\n"
    (PROJECT / "resolve.tsv").write_text(text, encoding="utf-8", newline="\n")


def generate():
    check_api()
    for step in ("glue", "values", "classes", "builtin"):
        subprocess.run([sys.executable, ROOT / "gen" / f"{step}.py"], check=True)
    write_lookups()


def build():
    blood = need("BLOOD_BIN", "blood")
    version = subprocess.run([blood, "--version"], capture_output=True, text=True, check=True).stdout.split()[1]
    if version != LOCK["blood"]:
        sys.exit(f"Blood {version} found, {LOCK['blood']} needed")
    env = dict(os.environ)
    if "BLOOD_LLVM" in env:
        env["BLOOD_CC"] = str(Path(env["BLOOD_LLVM"]) / "clang")
        env["PATH"] = env["BLOOD_LLVM"] + os.pathsep + env["PATH"]
    (PROJECT / "bin").mkdir(exist_ok=True)
    subprocess.run([blood, "build", "demo", "--emit", "cdylib", "-o", str(PROJECT / "bin" / "demo.dll")], cwd=ROOT, env=env, check=True)


def judge(name, marker, may_error, code, output):
    lines = output.splitlines()
    bad = [line for line in lines if any(word in line.lower() for word in ("leaked", "crash", "orphan"))]
    if not may_error:
        bad += [line for line in lines if "ERROR" in line]
    passed = code == 0 and not bad and (marker is None or f"{marker} PASS" in lines)
    return name, passed, code, bad, output


def is_docs_crash(engine, name, code, bad, output):
    finished = "loading_editor_layout" in output.split("DONE")[-1] and "Blood says hello" in output
    only_handler = all("CrashHandlerException" in line for line in bad)
    return name == "editor import" and engine.startswith(DOCS_CRASH_ENGINES) and code == ACCESS_VIOLATION and finished and only_handler


def test_engine(home, engine):
    """Each engine gets its own copy of the project and its own settings folder."""
    env = dict(os.environ, APPDATA=str(home / "roaming"), LOCALAPPDATA=str(home / "local"))
    for folder in ("roaming", "local"):
        (home / folder).mkdir(parents=True)
    project, imported = home / "project", home / "imported"
    for copy in (project, imported):
        shutil.copytree(PROJECT, copy, ignore=shutil.ignore_patterns(".godot"))
    (project / ".godot").mkdir()
    (project / ".godot" / "extension_list.cfg").write_text("res://demo.gdextension\n", encoding="utf-8")

    def script(entry):
        name, marker, may_error = entry
        command = [engine, *QUIET, "--verbose", "--fixed-fps", "60", "--path", str(project), "--script", f"res://{name}.gd"]
        return judge(name, marker, may_error, *run(command, project, env))

    def editor(_):
        return judge("editor import", None, False, *run([engine, *QUIET, "--path", str(imported), "--import"], imported, env))

    with ThreadPoolExecutor() as pool:
        jobs = [pool.submit(script, entry) for entry in SCRIPTS] + [pool.submit(editor, None)]
        results = [job.result() for job in jobs]
    for name, _, _, _, output in results:
        (home / f"{name.replace(' ', '-')}.log").write_text(output, encoding="utf-8")
    return results


def test():
    engines = need("REDOT_BIN").split(os.pathsep)
    names = [run([engine, "--version"], ROOT)[1].strip().splitlines()[0] for engine in engines]
    logs = BUILD / time.strftime("test-%Y%m%d-%H%M%S")
    with ThreadPoolExecutor() as pool:
        reports = list(pool.map(test_engine, [logs / str(i) for i in range(len(engines))], engines))
    print(f"logs: {logs.relative_to(ROOT).as_posix()}")
    failed = 0
    for engine, report in zip(names, reports):
        print(engine)
        for name, passed, code, bad, output in report:
            known = not passed and is_docs_crash(engine, name, code, bad, output)
            failed += not passed and not known
            print(f"  {'pass' if passed else 'known engine crash on exit' if known else 'FAIL'}  {name}" + ("" if passed else f"  (exit {code})"))
            for line in bad[:5]:
                print(f"        {line}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    commands = {"dump": dump, "generate": generate, "build": build, "test": test}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
