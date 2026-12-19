"""
memory.py - simple JSON memory so the agent remembers between runs.

Three small files in the projects/ folder:
  conversation.json  chat messages (newest MAX_CONVERSATION_MESSAGES kept)
  tasks.json         one record per finished task (newest MAX_TASKS kept)
  projects.json      project names and the files created for them
"""
import json
import logging
import os
from datetime import datetime
from pathlib import Path

import config

log = logging.getLogger("prady.memory")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Memory:
    def __init__(self, conversation_path=None, tasks_path=None, projects_path=None):
        config.ensure_directories()
        self.conversation_path = Path(conversation_path or config.CONVERSATION_FILE)
        self.tasks_path = Path(tasks_path or config.TASKS_FILE)
        self.projects_path = Path(projects_path or config.PROJECTS_FILE)
        for p in (self.conversation_path, self.tasks_path, self.projects_path):
            p.parent.mkdir(parents=True, exist_ok=True)

    # ---------- low-level file handling ----------
    def _load(self, path: Path, default):
        if not path.exists():
            return default
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, type(default)):
                return data
        except (json.JSONDecodeError, OSError):
            pass
        # Corrupt file: keep a backup and start fresh instead of crashing.
        try:
            os.replace(path, path.with_suffix(".corrupt.json"))
        except OSError:
            pass
        log.warning("Memory file %s was corrupt; reset.", path.name)
        return default

    def _save(self, path: Path, data) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)  # atomic: never leaves a half-written file

    # ---------- conversation ----------
    def add_message(self, role: str, content: str) -> None:
        msgs = self._load(self.conversation_path, [])
        msgs.append({"role": role, "content": str(content)[:4000], "time": _now()})
        self._save(self.conversation_path, msgs[-config.MAX_CONVERSATION_MESSAGES:])

    def get_conversation(self, limit: int = None) -> list:
        msgs = self._load(self.conversation_path, [])
        return msgs[-limit:] if limit else msgs

    def clear_conversation(self) -> None:
        self._save(self.conversation_path, [])

    # ---------- tasks ----------
    def add_task(self, record: dict) -> None:
        tasks = self._load(self.tasks_path, [])
        tasks.append({"time": _now(), **record})
        self._save(self.tasks_path, tasks[-config.MAX_TASKS:])

    def get_tasks(self, limit: int = None) -> list:
        tasks = self._load(self.tasks_path, [])
        return tasks[-limit:] if limit else tasks

    # ---------- projects ----------
    def register_project(self, name: str, files: list, task: str) -> None:
        projects = self._load(self.projects_path, {})
        entry = projects.get(name, {"files": []})
        entry["files"] = sorted(set(entry.get("files", [])) | set(files))[:100]
        entry["last_task"] = task[:300]
        entry["updated"] = _now()
        projects[name] = entry
        if len(projects) > config.MAX_PROJECTS:
            oldest = sorted(projects, key=lambda k: projects[k].get("updated", ""))
            for key in oldest[: len(projects) - config.MAX_PROJECTS]:
                del projects[key]
        self._save(self.projects_path, projects)

    def get_projects(self) -> dict:
        return self._load(self.projects_path, {})

    # ---------- helpers ----------
    def context_summary(self, n: int = 3) -> str:
        """Short text about recent tasks, given to the model as background."""
        lines = []
        for t in self.get_tasks(n):
            files = ", ".join(t.get("files", [])[:5]) or "no files"
            lines.append(f"- Task: {t.get('task', '')[:100]} | {t.get('status', '?')} | files: {files}")
        return "\n".join(lines)

    def clear_all(self) -> None:
        self._save(self.conversation_path, [])
        self._save(self.tasks_path, [])
        self._save(self.projects_path, {})
