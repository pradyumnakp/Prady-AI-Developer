"""
tools.py - the safe "hands" of the agent.

The AI model can only ask for the tools listed here. Every file operation is
locked inside the workspace folder, and programs are run with a timeout.
There is NO tool that runs arbitrary shell commands and NO tool that installs
packages or deletes files.
"""
import ast
import functools
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import config

log = logging.getLogger("prady.tools")


class ToolError(Exception):
    """A tool refused to do something (bad path, too big, ...)."""


# Code containing these patterns needs the user's confirmation before it runs.
DANGEROUS_PATTERNS = [
    (r"\bpip\s+install\b", "installs packages"),
    (r"-m\s+pip\b", "uses pip"),
    (r"\bos\.system\b", "runs shell commands"),
    (r"\bsubprocess\b", "starts other programs"),
    (r"\bshutil\.rmtree\b", "deletes folders"),
    (r"\bos\.(remove|unlink|rmdir|removedirs)\b", "deletes files"),
    (r"\.unlink\(", "deletes files"),
    (r"\.rmdir\(", "deletes folders"),
]


def _ok(message: str, **extra) -> dict:
    return {"ok": True, "output": message, **extra}


def _fail(message: str, **extra) -> dict:
    return {"ok": False, "output": message, **extra}


def _guard(func):
    """Turn exceptions into a normal {'ok': False} result so the agent never crashes."""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except ToolError as exc:
            return _fail(str(exc))
        except (OSError, UnicodeError) as exc:
            return _fail(f"File system problem: {exc}")
    return wrapper


class Tools:
    def __init__(self, workspace=None, confirm=None, timeout: int = None):
        self.workspace = Path(workspace or config.WORKSPACE_DIR).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        # confirm(message) -> bool. Default: deny anything that needs confirmation.
        self.confirm = confirm or (lambda message: False)
        self.timeout = timeout or config.EXECUTION_TIMEOUT
        self.reset_task()

    def reset_task(self) -> None:
        """Forget what happened in the previous task."""
        self.created = []   # files written during this task
        self.runs = []      # program runs during this task
        self._owned = set() # files the agent created in THIS task (safe to edit)

    # ---------- safety ----------
    def _safe_path(self, rel: str) -> Path:
        if not isinstance(rel, str) or not rel.strip() or "\x00" in rel:
            raise ToolError("Path must be a non-empty string.")
        rel = rel.strip().replace("\\", "/")          # treat Windows and Linux separators the same
        if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
            raise ToolError(f"Blocked: '{rel}' is an absolute path. Use paths inside the workspace.")
        target = (self.workspace / rel).resolve()
        if target != self.workspace and self.workspace not in target.parents:
            raise ToolError(f"Blocked: '{rel}' is outside the workspace.")
        return target

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.workspace).as_posix()

    def _may_modify(self, rel: str, action: str) -> bool:
        """Files created in this task are fine; any other existing file needs confirmation."""
        return rel in self._owned or bool(self.confirm(f"{action} existing file '{rel}'?"))

    # ---------- agent tools ----------
    @_guard
    def create_file(self, path: str, content: str) -> dict:
        if not isinstance(content, str):
            raise ToolError("'content' must be text.")
        if len(content.encode("utf-8")) > config.MAX_FILE_BYTES:
            raise ToolError("File is too large.")
        target = self._safe_path(path)
        rel = self._rel(target)
        if target.is_dir():
            raise ToolError(f"'{rel}' is a folder.")
        existed = target.exists()
        if existed and not self._may_modify(rel, "Overwrite"):
            raise ToolError(f"'{rel}' already exists and overwriting was not confirmed. "
                            "Use a different file name.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self._owned.add(rel)
        if rel not in self.created:
            self.created.append(rel)
        log.info("create_file %s (%d chars)", rel, len(content))
        return _ok(f"{'Overwrote' if existed else 'Created'} {rel} ({len(content)} characters).", path=rel)

    @_guard
    def edit_file(self, path: str, old: str, new: str) -> dict:
        if not isinstance(old, str) or not isinstance(new, str) or not old:
            raise ToolError("'old' and 'new' must be text and 'old' cannot be empty.")
        target = self._safe_path(path)
        rel = self._rel(target)
        if not target.is_file():
            raise ToolError(f"File '{rel}' does not exist.")
        text = target.read_text(encoding="utf-8")
        count = text.count(old)
        if count == 0:
            raise ToolError("The text to replace was not found. Use read_file to copy it exactly.")
        if count > 1:
            raise ToolError(f"The text to replace appears {count} times. Include more surrounding lines.")
        if not self._may_modify(rel, "Edit"):
            raise ToolError(f"Editing '{rel}' was not confirmed.")
        updated = text.replace(old, new, 1)
        if len(updated.encode("utf-8")) > config.MAX_FILE_BYTES:
            raise ToolError("Edited file would be too large.")
        target.write_text(updated, encoding="utf-8")
        self._owned.add(rel)
        if rel not in self.created:
            self.created.append(rel)
        log.info("edit_file %s", rel)
        return _ok(f"Edited {rel}.", path=rel)

    @_guard
    def read_file(self, path: str) -> dict:
        target = self._safe_path(path)
        if not target.is_file():
            raise ToolError(f"File '{path}' does not exist.")
        text = target.read_text(encoding="utf-8", errors="replace")
        if len(text) > 6000:
            text = text[:6000] + "\n...[file truncated]..."
        return _ok(text, path=self._rel(target))

    @_guard
    def list_files(self, path: str = ".") -> dict:
        base = self._safe_path(path)
        if not base.is_dir():
            raise ToolError(f"'{path}' is not a folder.")
        files = self._walk(base)
        if not files:
            return _ok("(empty)", files=[])
        return _ok("\n".join(files), files=files)

    @_guard
    def make_dir(self, path: str) -> dict:
        target = self._safe_path(path)
        target.mkdir(parents=True, exist_ok=True)
        return _ok(f"Folder ready: {self._rel(target)}", path=self._rel(target))

    @_guard
    def syntax_check(self, path: str) -> dict:
        """Check a .py file for syntax errors WITHOUT running it."""
        target = self._safe_path(path)
        rel = self._rel(target)
        if target.suffix != ".py" or not target.is_file():
            raise ToolError(f"'{rel}' is not an existing .py file.")
        source = target.read_text(encoding="utf-8", errors="replace")
        try:
            compile(source, rel, "exec")
        except SyntaxError as exc:
            line = (exc.text or "").strip()
            return _fail(f"SyntaxError in {rel} line {exc.lineno}: {exc.msg}\n  {line}", path=rel)
        return _ok(f"Syntax OK: {rel}", path=rel)

    @_guard
    def run_python(self, path: str, stdin: str = None) -> dict:
        """Run a .py file with a timeout and capture its output and errors."""
        target = self._safe_path(path)
        rel = self._rel(target)
        if target.suffix != ".py" or not target.is_file():
            raise ToolError(f"'{rel}' is not an existing .py file.")
        source = target.read_text(encoding="utf-8", errors="replace")
        for pattern, reason in DANGEROUS_PATTERNS:
            if re.search(pattern, source):
                if not self.confirm(f"'{rel}' {reason}. Run it anyway?"):
                    raise ToolError(f"Blocked: '{rel}' {reason}. Running it needs the user's confirmation. "
                                    "Rewrite it without that feature.")
                break
        command = [sys.executable, str(target)]
        shown = f"python {rel}"
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        timed_out = False
        try:
            proc = subprocess.run(command, cwd=str(target.parent), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=self.timeout, env=env,
                                  input=stdin if isinstance(stdin, str) else None,
                                  stdin=None if isinstance(stdin, str) else subprocess.DEVNULL)
            stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out, code = True, -1
            stdout = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = f"Timed out after {self.timeout} seconds (possible infinite loop or waiting for input)."
        limit = config.MAX_OUTPUT_CHARS
        stdout, stderr = stdout[-limit:], stderr[-limit:]
        run = {"command": shown, "returncode": code, "stdout": stdout, "stderr": stderr,
               "timed_out": timed_out, "ok": code == 0}
        self.runs.append(run)
        log.info("run_python %s -> %s", rel, code)
        text = f"$ {shown}\nexit code: {code}\n--- stdout ---\n{stdout or '(none)'}\n--- stderr ---\n{stderr or '(none)'}"
        return {"ok": code == 0, "output": text, "run": run}

    @_guard
    def inspect_project(self) -> dict:
        """Summarise every Python file (classes/functions) to understand a project quickly."""
        files = self._walk(self.workspace)
        if not files:
            return _ok("The workspace is empty.", files=[])
        lines = [f"{len(files)} file(s) in workspace:"]
        for rel in files:
            lines.append(f"- {rel}")
            if rel.endswith(".py"):
                try:
                    tree = ast.parse((self.workspace / rel).read_text(encoding="utf-8", errors="replace"))
                except SyntaxError:
                    lines.append("    (has a syntax error)")
                    continue
                doc = (ast.get_docstring(tree) or "").splitlines()[:1]
                if doc:
                    lines.append(f"    about: {doc[0]}")
                names = [f"class {n.name}" if isinstance(n, ast.ClassDef) else f"def {n.name}()"
                         for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
                if names:
                    lines.append("    contains: " + ", ".join(names[:15]))
        return _ok("\n".join(lines), files=files)

    # ---------- helpers for the dashboard (not available to the model) ----------
    def _walk(self, base: Path, limit: int = 200) -> list:
        out = []
        for p in sorted(base.rglob("*")):
            if p.is_file() and p.name != ".gitkeep" and "__pycache__" not in p.parts \
                    and not any(part.startswith(".") for part in p.relative_to(self.workspace).parts):
                out.append(self._rel(p))
                if len(out) >= limit:
                    break
        return out

    def workspace_files(self) -> list:
        return self._walk(self.workspace)

    def read_text_full(self, rel: str) -> str:
        target = self._safe_path(rel)
        return target.read_text(encoding="utf-8", errors="replace")

    def workspace_info(self) -> dict:
        files = self.workspace_files()
        size = sum((self.workspace / f).stat().st_size for f in files)
        return {"path": str(self.workspace), "files": len(files), "bytes": size}
