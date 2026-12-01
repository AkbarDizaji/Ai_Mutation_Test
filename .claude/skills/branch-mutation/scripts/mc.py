#!/usr/bin/env python3
"""Deterministic half of the branch-mutation skill.

Everything here is mechanical: finding the branch scope, building and
removing the temporary copy, picking tests, applying one bug at a time,
running tests, reverting and recording results. Understanding behaviour,
designing bugs and triage are left to the model.

Two hard rules are enforced in code, not only in the instructions:
  * a bug is only applied to changed lines of a mutable (or promoted) file
    (a bug may span several consecutive lines; at least one must be changed);
  * files are only ever written inside the temporary copy, with one exception:
    after cleanup, `apply-tests` adds the verified proposed tests to the
    original repository as new, uncommitted files. Nothing is ever committed.

Run `mc.py -h` for the commands. Every command except `init` and `replay`
takes `--run <run dir>`; `init` prints that directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_RUNS_ROOT = Path.home() / ".branch-mutation" / "runs"


def runs_root(cfg: dict) -> Path:
    """Where runs are kept: BRANCH_MUTATION_RUNS, else `runs_dir` in config.json, else the default."""
    return Path(os.environ.get("BRANCH_MUTATION_RUNS") or cfg.get("runs_dir") or DEFAULT_RUNS_ROOT).expanduser()
COPY_PREFIX = "branch-mutation-"
STATUSES = ("KILLED", "SURVIVED", "BUILD_ERROR", "TIMEOUT", "INVALID")
MAX_SPAN = 40  # most lines one bug may replace
BUILD_ENV = {
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "DOTNET_NOLOGO": "1",
    "DOTNET_CLI_UI_LANGUAGE": "en",
    "MSBUILDDISABLENODEREUSE": "1",
    "CI": "1",
}


# ---------------------------------------------------------------- helpers

def fail(msg: str, code: int = 1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_config() -> dict:
    return json.loads((SKILL_DIR / "config.json").read_text())


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def _glob_re(pattern: str):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        elif pattern[i] == "[" and "]" in pattern[i:]:
            j = pattern.index("]", i)
            out, i = out + pattern[i:j + 1], j + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + "$")


def matches(path: str, patterns) -> bool:
    return any(_glob_re(p).match(path) for p in patterns)


def git(repo, *args, check=True, data: bytes | None = None) -> bytes:
    cmd = ["git", "--no-optional-locks", "-C", str(repo), "-c", "core.quotepath=off", *args]
    res = subprocess.run(cmd, input=data, capture_output=True)
    if check and res.returncode != 0:
        fail(f"{' '.join(cmd)}\n{res.stderr.decode(errors='replace')}")
    return res.stdout


def gits(repo, *args, check=True) -> str:
    return git(repo, *args, check=check).decode("utf-8", errors="replace")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ranges(lines) -> list:
    out = []
    for n in sorted(set(lines)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def in_ranges(n: int, rs) -> bool:
    return any(a <= n <= b for a, b in rs)


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.rstrip().splitlines()[-n:])


def load_state(run: str) -> tuple[Path, dict]:
    run_dir = Path(run).expanduser().resolve()
    state = read_json(run_dir / "state.json")
    if state is None:
        fail(f"{run_dir} is not a run directory (no state.json). Run `mc.py init` first.")
    return run_dir, state


class copy_lock:
    """Only one command may use the temporary copy at a time (bugs are applied in it)."""

    def __init__(self, run_dir: Path, what: str):
        self.path, self.what = run_dir / "copy.lock", what

    def __enter__(self):
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    pid, other = self.path.read_text().split(" ", 1)
                    os.kill(int(pid), 0)
                except (ValueError, ProcessLookupError, FileNotFoundError):
                    self.path.unlink(missing_ok=True)  # stale lock from a finished process
                    continue
                fail(f"`{other.strip()}` is still using the copy (pid {pid}). "
                     f"Wait for it to finish before `{self.what}`; they must not run at the same time.")
            os.write(fd, f"{os.getpid()} {self.what}".encode())
            os.close(fd)
            return self
        fail(f"Could not lock the copy for `{self.what}`.")

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


def require_copy(state: dict) -> Path:
    copy = state.get("copy")
    if not copy or not Path(copy).exists():
        fail("No temporary copy. Run `mc.py workspace` first.")
    return Path(copy)


def stack_for(path: str, cfg: dict):
    for st in cfg["stacks"]:
        if matches(path, st["sources"]) or matches(path, st.get("tests", [])):
            return st
        if st["kind"] == "dotnet" and path.endswith(".cs"):
            return st
    return None


# --------------------------------------------------------------- snapshot

def snapshot(repo: Path, cfg: dict) -> dict:
    """Fingerprint of the original repo, compared again at cleanup."""
    untracked = [p for p in gits(repo, "ls-files", "--others", "--exclude-standard").splitlines()
                 if p and not matches(p, cfg["skip_untracked"])]
    h = hashlib.sha256()
    for p in sorted(untracked):
        f = repo / p
        h.update(p.encode())
        if f.is_file():
            h.update(f.read_bytes())
    status = [l for l in gits(repo, "status", "--porcelain=v1", "-uall").splitlines()
              if not matches(l[3:], cfg["skip_untracked"])]
    return {
        "head": gits(repo, "rev-parse", "HEAD").strip(),
        "branch": gits(repo, "rev-parse", "--abbrev-ref", "HEAD").strip(),
        "status": status,
        "diff_sha": sha(git(repo, "diff", "HEAD", "--binary")),
        "untracked_sha": h.hexdigest(),
    }


# ------------------------------------------------------------------- init

def cmd_init(a):
    cfg = load_config()
    repo = Path(gits(Path(a.repo).resolve(), "rev-parse", "--show-toplevel").strip())
    base = a.base or cfg.get("base_branch") or "main"
    for candidate in (base, f"origin/{base}"):
        if git(repo, "rev-parse", "--verify", "--quiet", candidate + "^{commit}", check=False):
            base = candidate
            break
    else:
        fail(f"Base branch '{base}' not found.")
    snap = snapshot(repo, cfg)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{repo.name}-{snap['branch']}-{stamp}")
    run_dir = Path(a.run_dir).expanduser().resolve() if a.run_dir else runs_root(cfg) / name
    run_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "repo": str(repo),
        "base": base,
        "merge_base": gits(repo, "merge-base", base, "HEAD").strip(),
        "head": snap["head"],
        "branch": snap["branch"],
        "started": datetime.now().isoformat(timespec="seconds"),
        "snapshot": snap,
        "copy": None,
    }
    write_json(run_dir / "state.json", state)
    print(run_dir)


# ------------------------------------------------------------------ scope

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
CONST_LINE = re.compile(r"\bconst\b|\breadonly\b|\d")


def changed_lines(repo: Path, merge_base: str, cfg: dict) -> dict:
    out: dict[str, set] = {}
    current = None
    diff = gits(repo, "diff", "-U0", "--no-color", "--no-ext-diff", "--find-renames",
                "--diff-filter=AMR", merge_base)
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else None
            if current:
                out.setdefault(current, set())
        elif line.startswith("@@") and current:
            m = HUNK.match(line)
            start, count = int(m.group(1)), int(m.group(2) or 1)
            out[current].update(range(start, start + count))
    for p in gits(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        if p and not matches(p, cfg["skip_untracked"]):
            f = repo / p
            try:
                n = len(f.read_text(errors="replace").splitlines())
            except (IsADirectoryError, FileNotFoundError):
                continue
            out[p] = set(range(1, n + 1))
    return out


def classify(path: str, cfg: dict) -> tuple[str, str]:
    if Path(path).suffix not in cfg["code_extensions"]:
        return "excluded", "not source code"
    if matches(path, cfg["excluded"]):
        return "excluded", "migration, generated code, translation or build output"
    if matches(path, cfg["tests"]):
        return "tests", "test code of the branch"
    if matches(path, cfg["low_value"]):
        return "low_value", "data model or constants"
    return "mutable", "behaviour code"


def cmd_scope(a):
    cfg = load_config()
    run_dir, state = load_state(a.run)
    repo = Path(state["repo"])
    old = read_json(run_dir / "scope.json", {})
    files = []
    for path, lines in sorted(changed_lines(repo, state["merge_base"], cfg).items()):
        if not lines:
            continue
        cat, why = classify(path, cfg)
        entry = {"path": path, "category": cat, "reason": why, "changed_lines": ranges(lines)}
        if cat == "low_value":
            text = (repo / path).read_text(errors="replace").splitlines()
            entry["constant_candidates"] = [
                n for n in sorted(lines)
                if n <= len(text) and CONST_LINE.search(text[n - 1])
                and not text[n - 1].lstrip().startswith(("//", "/*", "*"))
            ]
        files.append(entry)
    scope = {"files": files, "promoted": old.get("promoted", [])}
    write_json(run_dir / "scope.json", scope)

    by_cat: dict[str, list] = {}
    for f in files:
        by_cat.setdefault(f["category"], []).append(f)
    for cat in ("mutable", "low_value", "tests", "excluded"):
        print(f"\n[{cat}] {len(by_cat.get(cat, []))} file(s)")
        for f in by_cat.get(cat, []):
            extra = f"  constant candidates: {f['constant_candidates']}" if f.get("constant_candidates") else ""
            print(f"  {f['path']}  lines {f['changed_lines']}{extra}")
    if scope["promoted"]:
        print(f"\npromoted constant lines: {scope['promoted']}")
    candidates = any(f.get("constant_candidates") for f in files)
    if not by_cat.get("mutable") and not scope["promoted"]:
        if candidates:
            print("\nNO MUTABLE FILES. Review the constant candidates above; promote the ones that "
                  "set behaviour (limit, price, deadline) with `mc.py promote`, or stop.")
        else:
            print("\nNOTHING TO MUTATE: the branch changes no behaviour code and no behaviour "
                  "constants. Stop here.")
            sys.exit(3)


def cmd_promote(a):
    run_dir, _ = load_state(a.run)
    scope = read_json(run_dir / "scope.json") or fail("Run `mc.py scope` first.")
    path, _, line = a.at.rpartition(":")
    line = int(line)
    entry = next((f for f in scope["files"] if f["path"] == path), None)
    if not entry or entry["category"] != "low_value":
        fail(f"{path} is not a low-value file in scope.")
    if not in_ranges(line, entry["changed_lines"]):
        fail(f"{path}:{line} is not a changed line.")
    scope["promoted"] = [p for p in scope["promoted"] if (p["file"], p["line"]) != (path, line)]
    scope["promoted"].append({"file": path, "line": line, "reason": a.reason})
    write_json(run_dir / "scope.json", scope)
    print(f"promoted {path}:{line}")


def mutable_lines(scope: dict) -> dict:
    """file -> changed line ranges that may be mutated."""
    out = {f["path"]: f["changed_lines"] for f in scope["files"] if f["category"] == "mutable"}
    for p in scope.get("promoted", []):
        out.setdefault(p["file"], []).append([p["line"], p["line"]])
    return out


# -------------------------------------------------------------- workspace

def clone_tree(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    flag = "-cR" if sys.platform == "darwin" else "-R"  # APFS clone: instant, no extra space
    if subprocess.run(["cp", flag, str(src), str(dst)], capture_output=True).returncode != 0:
        shutil.copytree(src, dst, symlinks=True)


def cmd_workspace(a):
    cfg = load_config()
    run_dir, state = load_state(a.run)
    if state.get("copy") and Path(state["copy"]).exists():
        print(state["copy"])
        return
    repo = Path(state["repo"])
    if snapshot(repo, cfg)["head"] != state["head"]:
        fail("HEAD moved since `init`. Start a new run.")
    copy = Path(tempfile.mkdtemp(prefix=COPY_PREFIX)) / "repo"
    git(copy.parent, "clone", "--quiet", "--local", "--no-checkout", str(repo), str(copy))
    git(copy, "checkout", "--quiet", "--detach", state["head"])
    diff = git(repo, "diff", "HEAD", "--binary")
    if diff:
        git(copy, "apply", "--whitespace=nowarn", "-", data=diff)
    copied = []
    for p in gits(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        if p and not matches(p, cfg["skip_untracked"]) and (repo / p).is_file():
            (copy / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / p, copy / p)
            copied.append(p)
    ignored = gits(repo, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory").splitlines()
    for p in ignored:
        if p and not p.endswith("/") and matches(p, cfg["copy_local_config"]):
            (copy / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / p, copy / p)
            copied.append(p)
    for d in cfg.get("copy_ignored", []):
        if (repo / d).is_dir():
            clone_tree(repo / d, copy / d)
            copied.append(d + "/")
    same = sha(git(copy, "diff", "HEAD", "--binary")) == sha(diff)
    if not same:
        shutil.rmtree(copy.parent, ignore_errors=True)
        fail("The copy does not reproduce the uncommitted changes. Copy removed.")
    state["copy"] = str(copy)
    state["copied_extra"] = copied
    write_json(run_dir / "state.json", state)
    print(copy)
    if copied:
        print("also copied: " + ", ".join(copied))


# ---------------------------------------------------------- test selection

CS_TYPE = re.compile(r"\b(?:class|record|struct|interface|enum)\s+([A-Z]\w*)")
CS_NS = re.compile(r"^\s*namespace\s+([\w.]+)", re.M)
CS_TEST_ATTR = re.compile(r"\[(?:Fact|Theory|Test|TestMethod|TestCase)\b")
TS_IMPORT = re.compile(r"""(?:from\s*|import\s*\(?\s*)['"](\.{1,2}/[^'"]+)['"]""")


def walk(root: Path, exts) -> list:
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ("bin", "obj", ".git", "node_modules", "dist")]
        out += [Path(d) / f for f in files if Path(f).suffix in exts]
    return out


def word_re(names):
    return re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, names))) + r")\b")


def select_dotnet(copy: Path, st: dict, targets, changed_tests, cfg) -> dict:
    projects, skipped = [], []
    for proj in sorted(p for p in walk(copy, {".csproj"})
                       if matches(str(p.relative_to(copy)), st["test_projects"])):
        text = proj.read_text(errors="replace")
        rel = str(proj.relative_to(copy))
        if "Microsoft.NET.Test.Sdk" not in text and "<IsTestProject>true" not in text:
            continue
        marker = next((m for m in st["ui_markers"] if m in text), None)
        if marker:
            skipped.append({"project": rel, "reason": f"browser/UI tests ({marker}) - never run"})
            continue
        projects.append(proj)
    ui_dirs = [copy / Path(s["project"]).parent for s in skipped]

    files = {}
    for f in walk(copy, {".cs"}):
        rel = str(f.relative_to(copy))
        if matches(rel, cfg["excluded"]) or any(d in f.parents for d in ui_dirs):
            continue
        text = f.read_text(errors="replace")
        files[rel] = {"text": text, "types": set(CS_TYPE.findall(text)),
                      "is_test": bool(CS_TEST_ATTR.search(text))}
    names = set()
    for t in targets:
        names |= files.get(t, {}).get("types", set())
    included = set(targets)
    grew = bool(names)
    while grew:  # follow non-test code that uses a target type (services, test helpers)
        grew = False
        rx = word_re(names)
        for rel, info in files.items():
            if rel not in included and not info["is_test"] and rx.search(info["text"]):
                included.add(rel)
                if info["types"] - names:
                    names |= info["types"]
                    grew = True
    rx = word_re(names) if names else None
    out = []
    for proj in projects:
        pdir = str(proj.parent.relative_to(copy)) + "/"
        classes = []
        for rel, info in sorted(files.items()):
            if not rel.startswith(pdir) or not info["is_test"]:
                continue
            if rel in changed_tests or (rx and rx.search(info["text"])):
                ns = CS_NS.search(info["text"])
                prefix = ns.group(1) + "." if ns else ""
                classes += [f"{prefix}{c}." for c in sorted(info["types"])]
        if classes:
            sel = "|".join(f"FullyQualifiedName~{c}" for c in classes)
            flt = f"({sel})&{st['always_filter']}" if st.get("always_filter") else sel
            out.append({"project": str(proj.relative_to(copy)), "classes": classes, "filter": flt})
    return {"kind": "dotnet", "projects": out, "skipped": skipped}


def resolve_ts(src: Path, spec: str):
    base = (src.parent / spec).resolve()
    stem = base.with_suffix("") if base.suffix in (".js", ".mjs") else base
    for c in (base, stem.with_suffix(".ts"), stem.with_suffix(".tsx"), stem / "index.ts"):
        if c.is_file():
            return c
    return None


def select_vitest(copy: Path, st: dict, targets, changed_tests) -> dict:
    root = copy / st["root"]
    users: dict[Path, set] = {}
    all_files = walk(root, {".ts", ".tsx"})
    for f in all_files:
        for spec in TS_IMPORT.findall(f.read_text(errors="replace")):
            dep = resolve_ts(f, spec)
            if dep:
                users.setdefault(dep, set()).add(f.resolve())
    reach = {(copy / t).resolve() for t in targets}
    todo = list(reach)
    while todo:
        for u in users.get(todo.pop(), ()):
            if u not in reach:
                reach.add(u)
                todo.append(u)
    reach |= {(copy / t).resolve() for t in changed_tests}
    tests = sorted(str(f.relative_to(root.resolve())) for f in reach
                   if matches(str(f.relative_to(copy.resolve())), st["tests"]))
    return {"kind": "vitest", "root": st["root"], "files": tests, "build": st.get("build")}


def cmd_select_tests(a):
    cfg = load_config()
    run_dir, state = load_state(a.run)
    copy = require_copy(state)
    scope = read_json(run_dir / "scope.json") or fail("Run `mc.py scope` first.")
    allowed = mutable_lines(scope)
    test_files = [f["path"] for f in scope["files"] if f["category"] == "tests"]
    result = {}
    for st in cfg["stacks"]:
        targets = [p for p in allowed if matches(p, st["sources"])]
        changed_tests = [p for p in test_files if stack_for(p, cfg) is st]
        if not targets:
            continue
        if st["kind"] == "dotnet":
            sel = select_dotnet(copy, st, targets, changed_tests, cfg)
            empty = not sel["projects"]
        else:
            sel = select_vitest(copy, st, targets, changed_tests)
            empty = not sel["files"]
        sel["targets"] = targets
        result[st["name"]] = sel
        print(f"\n[{st['name']}] targets: {', '.join(targets)}")
        for s in sel.get("skipped", []):
            print(f"  skipped {s['project']}: {s['reason']}")
        for p in sel.get("projects", []):
            print(f"  {p['project']}: {', '.join(c.rstrip('.') for c in p['classes'])}")
        for f in sel.get("files", []):
            print(f"  {st['root']}/{f}")
        if empty:
            print("  WARNING: no unit test touches these files; every bug here will survive.")
    write_json(run_dir / "tests.json", result)


# ------------------------------------------------------------ test running

def run_cmd(cmd, cwd: Path, log: Path, timeout: float | None) -> tuple[int | None, float]:
    """Runs a shell command with output to a file (no pipes: build servers can hold them open)."""
    env = {**os.environ, **BUILD_ENV}
    start = time.monotonic()
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as out:
        out.write(f"\n$ {cmd}\n".encode())
        out.flush()
        proc = subprocess.Popen(cmd, cwd=cwd, shell=True, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL,  # some tools (codex) otherwise wait for input
                                env=env, start_new_session=True)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            code = None
    return code, time.monotonic() - start


def q(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


TRX_NS = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}


def parse_trx(path: Path) -> dict:
    if not path.exists():
        return {"executed": 0, "failures": [], "parsed": False}
    root = ET.parse(path).getroot()
    counters = root.find(".//t:ResultSummary/t:Counters", TRX_NS)
    executed = int(counters.get("executed", "0")) if counters is not None else 0
    failures = []
    for r in root.iterfind(".//t:UnitTestResult", TRX_NS):
        if r.get("outcome") == "Failed":
            msg = r.find(".//t:ErrorInfo/t:Message", TRX_NS)
            failures.append({"test": r.get("testName"),
                             "message": (msg.text or "").strip()[:800] if msg is not None else ""})
    return {"executed": executed, "failures": failures, "parsed": True}


def run_stack(copy: Path, sel: dict, work: Path, timeout: float | None, only: dict | None = None) -> dict:
    """Builds and tests one stack in the copy. Returns status pass|fail|build_error|timeout|crash|no_tests."""
    work.mkdir(parents=True, exist_ok=True)
    log = work / "log.txt"
    log.write_text("")
    deadline = time.monotonic() + timeout if timeout else None
    left = lambda: max(1.0, deadline - time.monotonic()) if deadline else None
    started = time.monotonic()
    executed, failures, crashed = 0, [], False

    def result(status):
        return {"status": status, "seconds": round(time.monotonic() - started, 1),
                "executed": executed, "failures": failures, "log": str(log),
                "log_tail": tail(log.read_text(errors="replace")) if status in ("build_error", "crash") else ""}

    if sel["kind"] == "dotnet":
        projects = only["projects"] if only else sel["projects"]
        for i, p in enumerate(projects):
            code, _ = run_cmd(f"dotnet build {q(p['project'])} -nologo -v q -nodeReuse:false", copy, log, left())
            if code is None:
                return result("timeout")
            if code != 0:
                return result("build_error")
            trx = work / f"r{i}.trx"
            trx.unlink(missing_ok=True)
            code, _ = run_cmd(f"dotnet test {q(p['project'])} --no-build --nologo --filter {q(p['filter'])} "
                              f"--logger {q('trx;LogFileName=' + str(trx))}", copy, log, left())
            if code is None:
                return result("timeout")
            r = parse_trx(trx)
            executed += r["executed"]
            failures += r["failures"]
            if code != 0 and not r["failures"]:
                crashed = True
    else:
        root = copy / sel["root"]
        if sel.get("build"):
            code, _ = run_cmd(sel["build"], root, log, left())
            if code is None:
                return result("timeout")
            if code != 0:
                return result("build_error")
        out = work / "vitest.json"
        out.unlink(missing_ok=True)
        files = only["files"] if only else sel["files"]
        code, _ = run_cmd("npx --no-install vitest run --reporter=json "
                          f"--outputFile={q(str(out))} " + " ".join(map(q, files)), root, log, left())
        if code is None:
            return result("timeout")
        data = read_json(out, {})
        executed = data.get("numTotalTests", 0)
        for tr in data.get("testResults", []):
            bad = [x for x in tr.get("assertionResults", []) if x.get("status") == "failed"]
            for x in bad:
                failures.append({"test": x.get("fullName"),
                                 "message": "\n".join(x.get("failureMessages", []))[:800]})
            if tr.get("status") == "failed" and not bad:
                failures.append({"test": tr.get("name"), "message": (tr.get("message") or "")[:800]})
        if code != 0 and not failures:
            crashed = True
    if failures:
        return result("fail")
    if crashed:
        return result("crash")
    return result("pass" if executed else "no_tests")


def cmd_baseline(a):
    run_dir, state = load_state(a.run)
    copy = require_copy(state)
    tests = read_json(run_dir / "tests.json") or fail("Run `mc.py select-tests` first.")
    baseline, red = {}, False
    for name, sel in tests.items():
        if sel["kind"] == "dotnet" and sel["projects"]:
            for p in sel["projects"]:  # warm-up: restore + first build, not counted in the baseline time
                code, _ = run_cmd(f"dotnet build {q(p['project'])} -nologo -v q -nodeReuse:false",
                                  copy, run_dir / "work" / "warmup.log", 600)
                if code is None:
                    fail(f"Restore/build of {p['project']} took over 10 minutes; see {run_dir / 'work' / 'warmup.log'}.")
        if not (sel.get("projects") or sel.get("files")):
            baseline[name] = {"status": "no_tests", "seconds": 0}
            continue
        r = run_stack(copy, sel, run_dir / "work" / f"baseline-{name}", None)
        baseline[name] = r
        print(f"[{name}] {r['status']}  {r['seconds']}s  {r['executed']} tests")
        if r["status"] not in ("pass", "no_tests"):
            red = True
            for f in r["failures"][:10]:
                print(f"  FAILED {f['test']}\n    {f['message'][:300]}")
            if r["log_tail"]:
                print(r["log_tail"])
    write_json(run_dir / "baseline.json", {"red": red, "stacks": baseline})
    if red:
        print("\nSTOP: the selected tests are not green without any bug. Every planted bug would "
              "look caught, so the run would mean nothing. Fix the branch's tests first.")
        sys.exit(2)


# ------------------------------------------------------------- mutations

def read_lines(f: Path):
    raw = f.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3 if bom else 0:].decode("utf-8")
    return raw, bom, text.splitlines(keepends=True)


def validate(m: dict, allowed: dict, copy: Path, cfg: dict, seen=None) -> str | None:
    for k in ("id", "file", "line", "original", "replacement"):
        if k not in m:
            return f"missing field '{k}'"
    if seen is not None and m["id"] in seen:
        return "duplicate id"
    if m["file"] not in allowed:
        return f"{m['file']} is not a mutable file of this branch"
    n = int(m["line"])
    end = int(m.get("end_line") or n)
    if end < n:
        return "end_line is before line"
    if end - n + 1 > MAX_SPAN:
        return f"a bug may span at most {MAX_SPAN} lines"
    if not any(in_ranges(k, allowed[m["file"]]) for k in range(n, end + 1)):
        return (f"line {n} was not changed by the branch" if end == n
                else f"no line in {n}-{end} was changed by the branch")
    if not stack_for(m["file"], cfg):
        return "no test stack configured for this file"
    f = copy / m["file"]
    if not f.is_file():
        return "file not found in the copy"
    _, _, lines = read_lines(f)
    if end > len(lines):
        return f"file has only {len(lines)} lines"
    actual = [l.rstrip("\r\n") for l in lines[n - 1:end]]
    expected = m["original"].split("\n")
    if [x.strip() for x in actual] != [x.strip() for x in expected]:
        where = f"line {n}" if end == n else f"lines {n}-{end}"
        shown = actual[0].strip() if end == n else "\n".join(actual)
        return f"original text does not match {where}; the text is: {shown!r}"
    if [x.strip() for x in m["replacement"].split("\n")] == [x.strip() for x in actual]:
        return "replacement is identical to the original"
    return None


def apply(m: dict, copy: Path) -> tuple[Path, bytes]:
    f = copy / m["file"]
    raw, bom, lines = read_lines(f)
    n = int(m["line"])
    end = int(m.get("end_line") or n)
    old = lines[n - 1]
    last = lines[end - 1]
    eol = "\r\n" if old.endswith("\r\n") else "\n"
    indent = old[: len(old) - len(old.lstrip())]
    new = m["replacement"].splitlines() or [""]
    if new[0] and not new[0][0].isspace():
        new[0] = indent + new[0].lstrip()
    tail_eol = eol if last.endswith(("\n", "\r")) else ""
    lines[n - 1:end] = [eol.join(new) + tail_eol]
    f.write_bytes((b"\xef\xbb\xbf" if bom else b"") + "".join(lines).encode("utf-8"))
    return f, raw


def revert(f: Path, raw: bytes) -> None:
    f.write_bytes(raw)
    if sha(f.read_bytes()) != sha(raw):
        fail(f"Could not restore {f} in the copy. Stop and inspect the copy.")


def timeout_for(cfg, baseline, stack) -> float:
    base = baseline["stacks"].get(stack, {}).get("seconds", 0) or 0
    factor = float(os.environ.get("BRANCH_MUTATION_TIMEOUT_FACTOR", cfg["timeout_factor"]))
    return max(factor * base, cfg["min_timeout_seconds"])


def execute(m: dict, ctx: dict) -> dict:
    cfg, copy, run_dir = ctx["cfg"], ctx["copy"], ctx["run_dir"]
    st = stack_for(m["file"], cfg)
    sel = ctx["tests"].get(st["name"])
    rec = {k: m.get(k) for k in ("id", "source", "file", "line", "end_line", "original", "replacement", "behavior")}
    if not sel or not (sel.get("projects") or sel.get("files")):
        rec.update(status="SURVIVED", note="no selected unit test covers this file", runs=[])
        return rec
    limit = timeout_for(cfg, ctx["baseline"], st["name"])
    runs = []
    for attempt in (1, 2):
        f, raw = apply(m, copy)
        try:
            r = run_stack(copy, sel, run_dir / "work" / f"{m['id']}-{attempt}", limit)
        finally:
            revert(f, raw)
        runs.append({k: r[k] for k in ("status", "seconds", "executed")})
        if r["status"] != "crash":  # a timeout is not retried: it would only cost the same wait again
            break
    rec["runs"] = runs
    rec["timeout_seconds"] = round(limit, 1)
    s = r["status"]
    if s == "fail":
        rec.update(status="KILLED", killed_by=r["failures"][:5])
    elif s == "build_error":
        rec.update(status="BUILD_ERROR", log_tail=r["log_tail"])
    elif s == "timeout":
        rec.update(status="TIMEOUT", note=f"over {round(limit)}s; not counted as caught")
    elif s == "crash":
        rec.update(status="KILLED", suspect="test run crashed twice without a named failing test",
                   log_tail=r["log_tail"])
    elif s == "no_tests":
        rec.update(status="SURVIVED", note="no test executed")
    else:
        rec.update(status="SURVIVED")
    return rec


def context(run_dir: Path, state: dict) -> dict:
    baseline = read_json(run_dir / "baseline.json") or fail("Run `mc.py baseline` first.")
    if baseline["red"]:
        fail("Baseline is red; mutations would mean nothing.", 2)
    return {"cfg": load_config(), "copy": require_copy(state), "run_dir": run_dir,
            "scope": read_json(run_dir / "scope.json"), "tests": read_json(run_dir / "tests.json"),
            "baseline": baseline}


def save_result(run_dir: Path, rec: dict, history=True) -> None:
    results = read_json(run_dir / "results.json", {})
    prev = results.get(rec["id"])
    if prev and history:
        rec["previous"] = prev.get("previous", []) + [{k: v for k, v in prev.items() if k != "previous"}]
    results[rec["id"]] = rec
    write_json(run_dir / "results.json", results)


def loc(r: dict) -> str:
    end = r.get("end_line")
    return f"{r['file']}:{r['line']}" + (f"-{end}" if end and int(end) != int(r["line"]) else "")


def print_result(rec: dict) -> None:
    extra = ""
    if rec["status"] == "KILLED":
        extra = rec.get("suspect") or ", ".join(f["test"] or "?" for f in rec.get("killed_by", [])[:2])
    elif rec["status"] == "INVALID":
        extra = rec.get("reason", "")
    elif rec.get("note"):
        extra = rec["note"]
    print(f"{rec['id']:>5}  {rec['status']:<11} {loc(rec)}  {extra}")


def cmd_check_spec(a):
    run_dir, state = load_state(a.run)
    cfg, copy = load_config(), require_copy(state)
    allowed = mutable_lines(read_json(run_dir / "scope.json"))
    spec = read_json(Path(a.spec) if a.spec else run_dir / "spec.json") or fail("spec not found")
    seen, bad = set(), 0
    for m in spec["mutations"]:
        err = validate(m, allowed, copy, cfg, seen)
        seen.add(m.get("id"))
        print(f"{m.get('id', '?'):>5}  {'OK' if not err else 'INVALID: ' + err}")
        bad += bool(err)
    sys.exit(1 if bad else 0)


def cmd_run(a):
    run_dir, _ = load_state(a.run)
    with copy_lock(run_dir, "run"):
        return _cmd_run(a)


def _cmd_run(a):
    run_dir, state = load_state(a.run)
    ctx = context(run_dir, state)
    spec_path = Path(a.spec).resolve() if a.spec else run_dir / "spec.json"
    spec = read_json(spec_path) or fail(f"{spec_path} not found")
    if spec_path != run_dir / "spec.json":
        shutil.copy2(spec_path, run_dir / "spec.json")
    spec.setdefault("base", state["base"])
    spec["promoted"] = ctx["scope"].get("promoted", [])
    write_json(run_dir / "spec.json", spec)  # self-contained for a later replay
    allowed = mutable_lines(ctx["scope"])
    only = set(a.only.split(",")) if a.only else None
    done = read_json(run_dir / "results.json", {})
    seen = set()
    for m in spec["mutations"]:
        if only and m.get("id") not in only:
            continue
        if not only and m.get("id") in done and not a.force:
            seen.add(m["id"])
            continue
        err = validate(m, allowed, ctx["copy"], ctx["cfg"], seen)
        seen.add(m.get("id"))
        if err:
            rec = {k: m.get(k) for k in ("id", "source", "file", "line", "end_line", "original", "replacement", "behavior")}
            rec.update(status="INVALID", reason=err)
        else:
            rec = execute(m, ctx)
        save_result(run_dir, rec, history=False)
        print_result(rec)


def cmd_rerun(a):
    run_dir, _ = load_state(a.run)
    with copy_lock(run_dir, "rerun"):
        return _cmd_rerun(a)


def _cmd_rerun(a):
    run_dir, state = load_state(a.run)
    ctx = context(run_dir, state)
    spec = read_json(run_dir / "spec.json")
    m = next((x for x in spec["mutations"] if x["id"] == a.id), None) or fail(f"{a.id} not in spec")
    err = validate(m, mutable_lines(ctx["scope"]), ctx["copy"], ctx["cfg"])
    if err:
        fail(err)
    rec = execute(m, ctx)
    save_result(run_dir, rec)
    print_result(rec)


def cmd_mark(a):
    run_dir, _ = load_state(a.run)
    results = read_json(run_dir / "results.json", {})
    rec = dict(results.get(a.id) or fail(f"no result for {a.id}"))
    rec.update(status=a.status, note=a.reason, marked_by="model")
    save_result(run_dir, rec)
    print_result(rec)


# --------------------------------------------------------- verify a test

def cmd_verify_test(a):
    run_dir, _ = load_state(a.run)
    with copy_lock(run_dir, "verify-test"):
        return _cmd_verify_test(a)


def _cmd_verify_test(a):
    run_dir, state = load_state(a.run)
    ctx = context(run_dir, state)
    cfg, copy = ctx["cfg"], ctx["copy"]
    spec = read_json(run_dir / "spec.json")
    m = next((x for x in spec["mutations"] if x["id"] == a.mutation), None) or fail("unknown mutation")
    src = Path(a.test_file).expanduser().resolve()
    dest = copy / a.dest
    if dest.exists():
        fail(f"{a.dest} already exists in the copy; give the proposed test a new file name.")
    if Path(a.dest).is_absolute() or ".." in Path(a.dest).parts:
        fail("--dest must be a path relative to the repo root.")
    st = stack_for(a.dest, cfg) or fail("no stack for --dest")
    sel = ctx["tests"].get(st["name"]) or fail(f"no selected tests for stack {st['name']}")
    text = src.read_text()
    if sel["kind"] == "dotnet":
        proj = next((p for p in sel["projects"] if a.dest.startswith(str(Path(p["project"]).parent) + "/")), None)
        proj = proj or fail("--dest must be inside a selected unit-test project")
        name = a.name or next(iter(CS_TYPE.findall(text)), None) or fail("give --name")
        flt = f"FullyQualifiedName~{name}"
        if st.get("always_filter"):
            flt = f"({flt})&{st['always_filter']}"
        only = {"projects": [{"project": proj["project"], "filter": flt}]}
    else:
        only = {"files": [str(Path(a.dest).relative_to(sel["root"]))]}
    limit = max(timeout_for(cfg, ctx["baseline"], st["name"]) * 2, 120)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    work = run_dir / "work" / f"verify-{a.mutation}-{int(time.time())}"
    try:
        green = run_stack(copy, sel, work / "original", limit, only)
        f, raw = apply(m, copy)
        try:
            red = run_stack(copy, sel, work / "mutated", limit, only)
        finally:
            revert(f, raw)
    finally:
        dest.unlink(missing_ok=True)
    ok_green = green["status"] == "pass" and green["executed"] > 0
    ok_red = red["status"] == "fail"
    entry = {"mutation": a.mutation, "test_file": str(src), "dest": a.dest,
             "green_on_original": ok_green, "red_with_bug": ok_red, "verified": ok_green and ok_red,
             "original_run": {k: green[k] for k in ("status", "executed", "failures", "log_tail")},
             "mutated_run": {k: red[k] for k in ("status", "executed", "failures", "log_tail")}}
    log = read_json(run_dir / "verifications.json", [])
    entry["attempt"] = 1 + sum(1 for v in log if v["mutation"] == a.mutation)
    log.append(entry)
    write_json(run_dir / "verifications.json", log)
    print(f"{a.mutation}: original={green['status']} ({green['executed']} tests)  "
          f"with bug={red['status']}  -> {'VERIFIED' if entry['verified'] else 'NOT VERIFIED'}")
    for r in (green, red):
        for x in r["failures"][:3]:
            print(f"  {x['test']}: {x['message'][:300]}")
        if r["log_tail"]:
            print(r["log_tail"])


# ---------------------------------------------------------- second model

SECOND_PROMPT = """You are reviewing a git branch for weak unit tests by planting realistic bugs.
Propose at most {max} bugs. Rules:
- Only change the ALLOWED LINES listed below (file:line). Anything else is rejected.
  A bug may replace several consecutive lines: add "end_line" and give all of them in "original"
  (joined with \\n). At least one of those lines must be allowed.
- Each bug must look like a mistake a real developer could make (wrong comparison, off-by-one,
  wrong variable, missing check, wrong rounding, swapped arguments, flag check inverted or forced,
  two steps done in the wrong order, a step left out),
  and must change something a user, customer or operator would notice.
- Prefer error paths and money, personal data, permissions and limits over the happy path.
- Do not modify files. Only answer.
Answer with JSON only, no prose, in this shape:
{{"mutations": [{{"id": "S1", "file": "<path>", "line": <n>, "original": "<exact current line text>",
  "replacement": "<new line text>", "behavior": "<the business rule this breaks, in plain words>"}}]}}

ALLOWED LINES:
{allowed}

BRANCH DIFF (base {base}):
{diff}
"""


def extract_json(text: str):
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    break
        start = text.find("{", start + 1)
    return None


def cmd_second_model(a):
    run_dir, _ = load_state(a.run)
    with copy_lock(run_dir, "second-model"):
        return _cmd_second_model(a)


def _cmd_second_model(a):
    cfg = load_config()
    run_dir, state = load_state(a.run)
    copy = require_copy(state)
    sm = cfg["second_model"]
    out = run_dir / "second-model.json"
    if not shutil.which(sm["binary"]):
        write_json(out, {"status": "unavailable", "reason": f"'{sm['binary']}' is not on PATH"})
        print(f"second model unavailable: '{sm['binary']}' is not on PATH. Continue without it.")
        return
    allowed = mutable_lines(read_json(run_dir / "scope.json"))
    allowed_txt = "\n".join(f"{p}: " + ", ".join(f"{x}-{y}" if x != y else str(x) for x, y in rs)
                            for p, rs in allowed.items())
    diff = gits(copy, "diff", "--no-color", "--no-ext-diff", state["merge_base"], "--", *allowed)
    prompt = run_dir / "second-model-prompt.txt"
    prompt.write_text(SECOND_PROMPT.format(max=sm["max_mutations"], allowed=allowed_txt,
                                           base=state["base"], diff=diff))
    answer = run_dir / "second-model-answer.txt"
    answer.write_text("")
    cmd = sm["command"].format(workdir=q(str(copy)), out=q(str(answer)), prompt_file=q(str(prompt)))
    code, secs = run_cmd(cmd, copy, run_dir / "second-model.log", sm["timeout_seconds"])
    text = answer.read_text(errors="replace") or (run_dir / "second-model.log").read_text(errors="replace")
    data = extract_json(text) if code == 0 else None
    if not data or not isinstance(data.get("mutations"), list):
        why = "timed out" if code is None else f"exit {code}" if code else "no JSON in the answer"
        write_json(out, {"status": "failed", "reason": why})
        print(f"second model failed ({why}); see {run_dir / 'second-model.log'}. Continue without it.")
        return
    seen, kept, rejected = set(), [], []
    for i, m in enumerate(data["mutations"][: sm["max_mutations"]], 1):
        m["id"], m["source"] = f"S{i}", "second"
        err = validate(m, allowed, copy, cfg, seen)
        seen.add(m["id"])
        (rejected if err else kept).append({**m, "reject_reason": err} if err else m)
    write_json(out, {"status": "ok", "seconds": round(secs), "candidates": kept, "rejected": rejected})
    print(f"second model: {len(kept)} in scope, {len(rejected)} rejected -> {out}")


# ----------------------------------------------------------------- report

def cmd_report(a):
    run_dir, state = load_state(a.run)
    scope = read_json(run_dir / "scope.json", {"files": [], "promoted": []})
    tests = read_json(run_dir / "tests.json", {})
    baseline = read_json(run_dir / "baseline.json", {"stacks": {}})
    results = read_json(run_dir / "results.json", {})
    triage = {t["mutation"]: t for t in read_json(run_dir / "triage.json", {"items": []})["items"]}
    verifs: dict[str, dict] = {}
    for v in read_json(run_dir / "verifications.json", []):
        verifs[v["mutation"]] = v  # last attempt wins
    second = read_json(run_dir / "second-model.json", {"status": "not run"})
    applied = {x["mutation"]: x for x in read_json(run_dir / "applied.json", {"tests": []})["tests"]}
    cfg = load_config()

    by = {s: [r for r in results.values() if r["status"] == s] for s in STATUSES}
    gaps, ineffective, untriaged = [], [], []
    for r in by["SURVIVED"]:
        t = triage.get(r["id"])
        if not t:
            untriaged.append(r)
        elif t.get("verdict") == "ineffective" and (t.get("evidence") or "").strip():
            ineffective.append((r, t))
        else:
            gaps.append((r, t))

    def code(s):
        if not (s or "").strip():
            return "(line removed)"
        return "`" + " ⏎ ".join(x.strip() for x in (s or "").strip().split("\n")).replace("`", "'") + "`"

    L = [f"# Missing tests: {state['branch']}", ""]
    if gaps:
        for i, (r, t) in enumerate(gaps, 1):
            v = verifs.get(r["id"])
            mark = "verified" if v and v["verified"] else "UNVERIFIED"
            L.append(f"{i}. {t.get('behavior') or r.get('behavior')} ({loc(r)}, test {mark})")
    elif untriaged:
        L.append(f"{len(untriaged)} planted bug(s) survived and are not triaged yet (see below).")
    else:
        L.append(f"No missing tests found: none of the {len(results)} planted bugs got past the tests"
                 + (" without a recorded reason." if by["SURVIVED"] else "."))
    if by["TIMEOUT"]:
        L.append(f"\nAlso {len(by['TIMEOUT'])} bug(s) made the tests hang (see Timeouts); not counted as caught.")
    L.append("")

    for i, (r, t) in enumerate(gaps, 1):
        v = verifs.get(r["id"])
        L += [f"## {i}. {t.get('behavior') or r.get('behavior')}", "",
              f"- **Behaviour:** {t.get('behavior') or r.get('behavior')}",
              f"- **Risk:** {t.get('risk', '-')}",
              f"- **Planted bug ({r['id']}):** `{loc(r)}`  {code(r['original'])} -> {code(r['replacement'])}",
              f"- **Why current tests miss it:** {t.get('current_gap', '-')}"]
        if t.get("verdict") == "ineffective":
            L.append("- **Note:** marked ineffective without evidence, so it counts as a real gap.")
        pt = t.get("proposed_test") or {}
        added = applied.get(r["id"])
        src = Path(state["repo"]) / added["dest"] if added else Path(pt["file"]) if pt.get("file") else None
        if src and src.exists():
            lang = "csharp" if src.suffix == ".cs" else "ts"
            where = (f"added to the repo, uncommitted: `{added['dest']}`" if added and not added.get("shared")
                     else f"in `{added['dest']}`, shared with {added['shared']}" if added
                     else f"not added to the repo: `{pt.get('dest', '')}`")
            L += [f"- **Proposed test:** {where}", "",
                  f"```{lang}", src.read_text().rstrip(), "```", ""]
        else:
            L.append("- **Proposed test:** -")
        if v and v["verified"]:
            L.append("- **Verified:** yes - green on the original code, red with this bug.")
        elif v:
            L.append(f"- **Verified:** NO (unverified after {v['attempt']} attempt(s)): original="
                     f"{v['original_run']['status']}, with bug={v['mutated_run']['status']}.")
        else:
            L.append("- **Verified:** not run.")
        L.append("")

    if by["TIMEOUT"]:
        L += ["## Timeouts (not counted as caught)", ""]
        L += [f"- {r['id']} `{loc(r)}` {code(r['replacement'])}: {r.get('behavior', '')} - {r.get('note', '')}"
              for r in by["TIMEOUT"]] + [""]
    if untriaged:
        L += ["## Survived, not triaged", ""]
        L += [f"- {r['id']} `{loc(r)}` {code(r['original'])} -> {code(r['replacement'])}: {r.get('behavior', '')}"
              for r in untriaged] + [""]
    if ineffective:
        L += ["## Survived but ineffective (no test needed)", ""]
        L += [f"- {r['id']} `{loc(r)}` {code(r['replacement'])}: {t['evidence']}"
              for r, t in ineffective] + [""]
    if by["KILLED"]:
        L += ["## Caught by existing tests", ""]
        for r in by["KILLED"]:
            who = r.get("suspect") or ", ".join(f["test"] or "?" for f in r.get("killed_by", [])[:3])
            L.append(f"- {r['id']} {r.get('behavior', '')} - `{loc(r)}` - {who}")
        L.append("")
    if by["BUILD_ERROR"] or by["INVALID"]:
        L += ["## Not executed", ""]
        L += [f"- {r['id']} BUILD_ERROR `{loc(r)}` {code(r['replacement'])}" for r in by["BUILD_ERROR"]]
        L += [f"- {r['id']} INVALID: {r.get('reason')}" for r in by["INVALID"]]
        L.append("")

    counts = {c: sum(f["category"] == c for f in scope["files"]) for c in ("mutable", "low_value", "tests", "excluded")}
    L += ["## Run facts", "",
          f"- Branch `{state['branch']}` at `{state['head'][:10]}` vs `{state['base']}` (merge base `{state['merge_base'][:10]}`); uncommitted changes included.",
          f"- Scope: {counts['mutable']} mutable, {counts['low_value']} low-value, {counts['tests']} test, {counts['excluded']} excluded file(s); promoted constant lines: {len(scope.get('promoted', []))}.",
          "- Planted: " + ", ".join(f"{len(by[s])} {s}" for s in STATUSES) + "."]
    for name, sel in tests.items():
        b = baseline["stacks"].get(name, {})
        what = ", ".join(c.rstrip(".").rsplit(".", 1)[-1] for p in sel.get("projects", []) for c in p["classes"]) \
            or ", ".join(sel.get("files", [])) or "none"
        L.append(f"- Tests [{name}]: {what}; baseline {b.get('status')} in {b.get('seconds')}s.")
        for s in sel.get("skipped", []):
            L.append(f"- Never run: {s['project']} ({s['reason']}).")
    factor = os.environ.get("BRANCH_MUTATION_TIMEOUT_FACTOR", cfg["timeout_factor"])
    L.append(f"- Timeout: {factor}x baseline (min {cfg['min_timeout_seconds']}s).")
    sm = second["status"]
    if sm == "ok":
        L.append(f"- Second model: {len(second.get('candidates', []))} in-scope proposal(s), "
                 f"{sum(1 for r in results.values() if r.get('source') == 'second')} used.")
    else:
        L.append(f"- Second model: NOT USED ({second.get('reason', sm)}). Bugs come from one model only.")
    integ = state.get("integrity")
    L.append(f"- Original repo unchanged during the run: {integ['unchanged'] if integ else 'not checked yet (cleanup pending)'}.")
    files = sorted({x["dest"] for x in applied.values()})
    if files:
        L.append(f"- Proposed tests added to the repo (uncommitted, {len(files)} file(s)); remove them with: "
                 "`rm " + " ".join(files) + "`")
    L.append(f"- Replay without a model: `python3 {Path(__file__).resolve()} replay --repo {state['repo']} --spec {run_dir / 'spec.json'}`")
    (run_dir / "report.md").write_text("\n".join(L) + "\n")
    print(run_dir / "report.md")


# ------------------------------------------------------------ apply tests

def cmd_apply_tests(a):
    """After cleanup: add each verified proposed test to the repo as a new, uncommitted file."""
    cfg = load_config()
    run_dir, state = load_state(a.run)
    if state.get("copy") or not state.get("integrity"):
        fail("Run `mc.py cleanup` first.")
    repo = Path(state["repo"])
    triage = read_json(run_dir / "triage.json", {"items": []})["items"]
    verifs = {}
    for v in read_json(run_dir / "verifications.json", []):
        verifs[v["mutation"]] = v
    applied, by_source, skipped = [], {}, []
    for t in triage:
        pt = t.get("proposed_test") or {}
        mid = t.get("mutation")
        if t.get("verdict") != "gap" or not pt.get("file") or not pt.get("dest"):
            continue
        if not (verifs.get(mid) or {}).get("verified"):
            skipped.append(f"{mid}: not verified, left in {pt['file']}")
            continue
        src = Path(pt["file"]).resolve()
        if str(src) in by_source:  # one test file covering several bugs
            first_dest, first_id = by_source[str(src)]
            applied.append({"mutation": mid, "dest": first_dest, "shared": first_id})
            continue
        dest = Path(pt["dest"])
        if dest.is_absolute() or ".." in dest.parts or not matches(str(dest), cfg["tests"]):
            skipped.append(f"{mid}: {dest} is not a test path")
            continue
        if (repo / dest).exists():
            skipped.append(f"{mid}: {dest} already exists in the repo")
            continue
        (repo / dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, repo / dest)
        by_source[str(src)] = (str(dest), mid)
        applied.append({"mutation": mid, "dest": str(dest)})
        print(f"added {dest}  ({mid})")
    write_json(run_dir / "applied.json", {"tests": applied, "skipped": skipped})
    for s in skipped:
        print(f"skipped {s}")
    for src in by_source:  # the draft now lives in the repo; keep no second copy
        Path(src).unlink(missing_ok=True)
    proposed = run_dir / "proposed"
    if proposed.is_dir() and not any(proposed.iterdir()):
        proposed.rmdir()
    added = sorted(dest for dest, _ in by_source.values())
    projects = set()
    for d in added:
        if d.endswith(".cs"):  # each test was verified alone; make sure they also build together
            proj = next((p for parent in (repo / d).parents for p in parent.glob("*.csproj")), None)
            if proj:
                projects.add(str(proj.relative_to(repo)))
    for proj in sorted(projects):
        code, _ = run_cmd(f"dotnet build {q(proj)} -nologo -v q -nodeReuse:false", repo,
                          run_dir / "work" / "apply-build.log", 600)
        print(f"build {proj}: {'ok' if code == 0 else 'FAILED - see ' + str(run_dir / 'work' / 'apply-build.log')}")
    if added:
        print("\nRemove them later with:\n  rm " + " ".join(added))


# ---------------------------------------------------------------- cleanup

def cmd_cleanup(a):
    cfg = load_config()
    run_dir, state = load_state(a.run)
    copy = state.get("copy")
    if copy:
        parent = Path(copy).parent
        tmp_root = Path(tempfile.gettempdir()).resolve()
        if not parent.name.startswith(COPY_PREFIX) or tmp_root not in parent.resolve().parents:
            fail(f"Refusing to delete {parent}: not a temporary copy made by this skill.")
        shutil.rmtree(parent, ignore_errors=True)
        print(f"removed {parent}")
    now = snapshot(Path(state["repo"]), cfg)
    diffs = [k for k in ("head", "status", "diff_sha", "untracked_sha") if now[k] != state["snapshot"][k]]
    state["copy"] = None
    state["integrity"] = {"unchanged": not diffs, "changed": diffs}
    write_json(run_dir / "state.json", state)
    if diffs:
        print(f"WARNING: the original repo differs from the start of the run in: {', '.join(diffs)}. "
              "If you did not edit it yourself meanwhile, investigate.")
    else:
        print("original repo unchanged")


# ----------------------------------------------------------------- replay

def cmd_replay(a):
    spec_path = Path(a.spec).expanduser().resolve()
    spec = read_json(spec_path) or fail("spec not found")
    me = [sys.executable, str(Path(__file__).resolve())]

    def step(*args, ok=(0,)):
        code = subprocess.run(me + list(args)).returncode
        if code not in ok:
            raise SystemExit(code)

    out = subprocess.run(me + ["init", "--repo", a.repo, "--base", spec.get("base", "")],
                         capture_output=True, text=True)
    if out.returncode:
        fail(out.stderr)
    run = out.stdout.strip()
    print(f"run dir: {run}", flush=True)
    try:
        step("scope", "--run", run, ok=(0, 3))
        for p in spec.get("promoted", []):
            step("promote", "--run", run, "--at", f"{p['file']}:{p['line']}", "--reason", p.get("reason", "replay"))
        step("workspace", "--run", run)
        step("select-tests", "--run", run)
        step("baseline", "--run", run)
        step("run", "--run", run, "--spec", str(spec_path))
        step("report", "--run", run)
    finally:
        if not a.keep:
            subprocess.run(me + ["cleanup", "--run", run])
            subprocess.run(me + ["report", "--run", run], capture_output=True)


# ------------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, run=True, **kw):
        s = sub.add_parser(name, **kw)
        if run:
            s.add_argument("--run", required=True, help="run directory printed by init")
        s.set_defaults(fn=fn)
        return s

    s = add("init", cmd_init, run=False, help="start a run; prints the run directory")
    s.add_argument("--repo", default=".")
    s.add_argument("--base")
    s.add_argument("--run-dir")
    add("scope", cmd_scope, help="step 1: changed files and lines, in four categories")
    s = add("promote", cmd_promote, help="step 1: make a behaviour constant in a low-value file mutable")
    s.add_argument("--at", required=True, help="path:line")
    s.add_argument("--reason", required=True)
    add("workspace", cmd_workspace, help="step 2: create the temporary copy")
    add("select-tests", cmd_select_tests, help="step 3: related unit tests (never browser tests)")
    add("baseline", cmd_baseline, help="step 4: run the selected tests with no bug; exit 2 if red")
    add("second-model", cmd_second_model, help="step 7: independent proposals from a second model")
    s = add("check-spec", cmd_check_spec, help="validate a spec without running anything")
    s.add_argument("--spec")
    s = add("run", cmd_run, help="step 8: apply, test and revert each bug in the spec")
    s.add_argument("--spec")
    s.add_argument("--only", help="comma-separated ids")
    s.add_argument("--force", action="store_true", help="re-run ids that already have a result")
    s = add("rerun", cmd_rerun, help="step 8: run one bug again (e.g. failure looked unrelated)")
    s.add_argument("--id", required=True)
    s = add("mark", cmd_mark, help="step 8: override a status after review, with a reason")
    s.add_argument("--id", required=True)
    s.add_argument("--status", required=True, choices=STATUSES)
    s.add_argument("--reason", required=True)
    s = add("verify-test", cmd_verify_test, help="step 10: proposed test green on original, red with bug")
    s.add_argument("--mutation", required=True)
    s.add_argument("--test-file", required=True, help="the proposed test file (in the run dir)")
    s.add_argument("--dest", required=True, help="where it goes, relative to the repo root")
    s.add_argument("--name", help="test class or test name filter (dotnet)")
    add("report", cmd_report, help="step 11: write report.md")
    add("cleanup", cmd_cleanup, help="step 11: delete the copy and check the repo is untouched")
    add("apply-tests", cmd_apply_tests, help="step 11: add verified proposed tests to the repo, uncommitted")
    s = add("replay", cmd_replay, run=False, help="re-run a saved spec end to end, no model")
    s.add_argument("--spec", required=True)
    s.add_argument("--repo", default=".")
    s.add_argument("--keep", action="store_true", help="keep the temporary copy")
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
