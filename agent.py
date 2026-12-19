"""
agent.py - the decision-maker.

Loop:  PLAN -> pick a tool -> run it -> observe the result -> (fix errors) -> finish.
The model can only choose from ALLOWED_TOOLS; anything else is rejected.
"""
import inspect
import json
import logging
import re

import config
from brain import BrainError

log = logging.getLogger("prady.agent")

SYSTEM_PROMPT = """You are Prady AI Developer, a careful Python coding agent running on Windows.
You work ONLY inside a sandbox workspace and cannot run shell commands.
Reply with exactly ONE JSON object and nothing else, in this format:
{"thought": "<one short sentence>", "tool": "<tool name>", "args": {...}}

Tools:
- create_file {"path": "...", "content": "..."}  write a whole file
- edit_file {"path": "...", "old": "exact old text", "new": "replacement"}  small fix
- read_file {"path": "..."}
- list_files {"path": "."}
- make_dir {"path": "..."}
- syntax_check {"path": "x.py"}  check syntax without running
- run_python {"path": "x.py"}  run a program (15 second limit, no keyboard input)
- inspect_project {}  summary of all Python files
- finish {"summary": "..."}  call when the task is done and verified

Rules:
1. Use relative paths with forward slashes. Put all files of a task in ONE folder named after the project, e.g. "calculator/calculator.py".
2. Programs must not need input() while being tested. Put logic in functions, guard the menu with if __name__ == "__main__":, and write a small unittest file (test_x.py that ends with unittest.main()) or a demo that prints results.
3. Use only the Python standard library. Never use pip install.
4. After writing code, verify it with run_python. If a tool reports an error, read it, then fix the cause with edit_file (small change) or create_file (rewrite).
5. For questions like "explain this file", use read_file or inspect_project, then call finish with the explanation in "summary".
6. Never invent tool names. One tool per reply."""

PLAN_INSTRUCTION = ('Before using tools, make a plan. Reply with JSON only: '
                    '{"project_name": "short_folder_name", "plan": ["step 1", "step 2", "..."]} '
                    "(3 to 6 short steps).")

ALLOWED_TOOLS = ["create_file", "edit_file", "read_file", "list_files", "make_dir",
                 "syntax_check", "run_python", "inspect_project"]


def _clean_name(name) -> str:
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "")).strip("_")[:40]
    return name or "project"


class Agent:
    def __init__(self, brain, tools, memory, max_repairs: int = None, max_steps: int = None):
        self.brain = brain
        self.tools = tools
        self.memory = memory
        self.max_repairs = config.MAX_REPAIR_ATTEMPTS if max_repairs is None else max_repairs
        self.max_steps = max_steps or config.MAX_AGENT_STEPS

    # ---------- calling a tool safely ----------
    def _call_tool(self, name: str, args: dict) -> dict:
        method = getattr(self.tools, name)
        allowed = set(inspect.signature(method).parameters)
        clean = {k: v for k, v in args.items() if k in allowed}
        try:
            return method(**clean)
        except TypeError as exc:
            return {"ok": False, "output": f"Bad arguments for {name}: {exc}"}

    def run(self, task: str, on_event=None) -> dict:
        events = []

        def emit(kind: str, message: str):
            ev = {"type": kind, "message": message}
            events.append(ev)
            log.info("[%s] %s", kind, message)
            if on_event:
                on_event(ev)

        self.tools.reset_task()
        self.memory.add_message("user", task)
        state = {"failures": 0, "last_error": None, "steps": 0, "plan": [], "project": None}
        errors = []

        def finish(success: bool, summary: str) -> dict:
            files = list(self.tools.created)
            result = {"success": success, "summary": summary, "plan": state["plan"],
                      "project": state["project"], "files": files, "runs": list(self.tools.runs),
                      "errors": errors, "repairs": min(state["failures"], self.max_repairs),
                      "steps": state["steps"], "events": events}
            emit("final", ("Done: " if success else "Stopped: ") + summary[:200])
            self.memory.add_message("assistant", summary)
            self.memory.add_task({"task": task[:300], "status": "success" if success else "failed",
                                  "summary": summary[:500], "project": state["project"], "files": files,
                                  "repairs": result["repairs"], "steps": state["steps"],
                                  "last_error": (errors[-1][:300] if errors else None)})
            if state["project"] and files:
                self.memory.register_project(state["project"], files, task)
            return result

        # ----- build the conversation given to the model -----
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        ctx = self.memory.context_summary()
        if ctx:
            messages.append({"role": "system", "content": "Recent tasks (background only):\n" + ctx})
        existing = self.tools.workspace_files()
        if existing:
            messages.append({"role": "system", "content": "Files already in workspace (user files; "
                             "do not overwrite them):\n" + "\n".join(existing[:40])})
        messages.append({"role": "user", "content": task})

        # ----- step 1: plan -----
        emit("status", "Understanding the task and making a plan...")
        try:
            plan = self.brain.chat_json(messages + [{"role": "user", "content": PLAN_INSTRUCTION}])
        except BrainError as exc:
            errors.append(str(exc))
            emit("error", str(exc))
            return finish(False, f"Could not reach the AI model: {exc}")
        steps = plan.get("plan") if isinstance(plan.get("plan"), list) else []
        state["plan"] = [str(s)[:200] for s in steps][:8]
        state["project"] = _clean_name(plan.get("project_name"))
        emit("plan", "Plan:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(state["plan"], 1)))
        messages.append({"role": "assistant", "content": json.dumps(
            {"project_name": state["project"], "plan": state["plan"]})})
        messages.append({"role": "user", "content": f"Plan accepted. Folder name: {state['project']}. "
                                                    "Now carry it out with ONE tool per reply."})

        # ----- step 2: tool loop -----
        invalid = 0
        for _ in range(self.max_steps):
            state["steps"] += 1
            try:
                action = self.brain.chat_json(messages)
            except BrainError as exc:
                errors.append(str(exc))
                emit("error", str(exc))
                return finish(False, f"The AI model stopped responding properly: {exc}")

            tool = str(action.get("tool", "")).strip()
            args = action.get("args") if isinstance(action.get("args"), dict) else {}
            messages.append({"role": "assistant", "content": json.dumps(action)[:3000]})

            if tool == "finish":
                summary = str(args.get("summary") or action.get("summary") or "Task finished.")
                if state["last_error"]:
                    return finish(False, summary + f"\n\nNote: the last problem was not resolved: "
                                                   f"{state['last_error'][:200]}")
                return finish(True, summary)

            if tool not in ALLOWED_TOOLS:
                invalid += 1
                emit("error", f"Model asked for unknown tool '{tool}' (rejected).")
                if invalid >= 3:
                    return finish(False, "The model kept choosing invalid tools.")
                messages.append({"role": "user", "content": f"'{tool}' is not a tool. "
                                 f"Use one of: {', '.join(ALLOWED_TOOLS)}, finish."})
                continue

            emit("tool_call", f"{tool}({', '.join(f'{k}=' + repr(str(v)[:40]) for k, v in args.items())})")
            result = self._call_tool(tool, args)
            observation = [f"Result of {tool}: {'OK' if result['ok'] else 'ERROR'}\n{result['output'][:2500]}"]
            emit("tool_result" if result["ok"] else "error", result["output"][:400])

            # automatic syntax check after writing Python code
            failed_path, failed = args.get("path"), not result["ok"]
            if result["ok"] and tool in ("create_file", "edit_file") and str(args.get("path", "")).endswith(".py"):
                check = self.tools.syntax_check(args["path"])
                observation.append(f"Automatic syntax check: {check['output']}")
                if not check["ok"]:
                    emit("error", check["output"])
                    failed = True
                elif state.get("error_kind") == "syntax":
                    state["last_error"] = None   # the syntax problem was fixed
            if tool == "syntax_check" and result["ok"] and state["last_error"]:
                state["last_error"] = None
            if tool == "run_python":
                if result["ok"]:
                    state["last_error"] = None
                else:
                    failed = True

            # fixable failures count toward the repair limit
            if failed and (tool in ("run_python", "syntax_check") or "Automatic syntax check" in observation[-1]):
                state["failures"] += 1
                detail = (result["output"] if tool in ("run_python", "syntax_check") else observation[-1])
                state["last_error"] = detail
                state["error_kind"] = "run" if tool == "run_python" else "syntax"
                errors.append(detail[-600:])
                if state["failures"] > self.max_repairs:
                    emit("error", f"Reached the limit of {self.max_repairs} automatic repair attempts.")
                    return finish(False, f"Automatic repair failed after {self.max_repairs} attempts. "
                                         f"Last error: {detail[-300:]}")
                emit("repair", f"Error found. Asking the model to fix it "
                               f"(repair attempt {state['failures']} of {self.max_repairs}).")
                observation.append(f"This is a failure. Fix the cause (repair attempt "
                                   f"{state['failures']} of {self.max_repairs}), then run again.")
            elif failed:
                errors.append(result["output"][-300:])
            messages.append({"role": "user", "content": "\n".join(observation)})

        return finish(False, f"Stopped after {self.max_steps} steps without finishing.")
