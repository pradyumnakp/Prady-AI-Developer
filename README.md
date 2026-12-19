# Prady AI Developer

*Your Personal AI Software Development Agent* — a free, local AI coding agent.
You type what you want ("Create a Python calculator"); the agent plans, writes files,
runs them, reads the errors and fixes them (up to 3 times). Everything runs on your laptop.

**Stack:** Python · Ollama (Qwen 3.5 4B) · Streamlit · JSON memory · no paid APIs.

---

## 1. Setup (Windows 11, PowerShell)

```powershell
# 1. Install Python 3.10+ from python.org (tick "Add Python to PATH"), then check:
python --version

# 2. Install Ollama from https://ollama.com/download, then download the model:
ollama pull qwen3.5:4b
ollama list            # confirm the EXACT tag shown here

# 3. Go to the project folder and create a virtual environment
cd C:\path\to\Prady-AI-Developer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# If PowerShell blocks scripts, run once:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

# 4. Install the only dependency
pip install -r requirements.txt

# 5. (Optional) use a different model tag if `ollama list` shows another name
$env:PRADY_MODEL = "your-model-tag"

# 6. Run the tests, then start the dashboard
python -m unittest discover -s tests -v
streamlit run app.py
```
The dashboard opens at http://localhost:8501. Ollama must be running (it normally starts
automatically after installation; otherwise run `ollama serve` in another window).

## 2. How to use the dashboard
1. Check the sidebar: green means Ollama and the model are ready.
2. Type an instruction in the chat box, e.g. *Create a Python calculator with unit tests*.
3. Watch the live status (plan → tool calls → errors → repairs).
4. Open **Files & Code** to read the code, **Terminal & Errors** for program output,
   **Task History** for earlier tasks. Generated files are in the `workspace/` folder.
5. **Clear conversation** wipes the chat (task history is kept).

Tip: a 4B model on a laptop CPU can take a minute per step. Small, clear tasks work best.

## 3. Architecture

```
You → app.py (Streamlit) → agent.py (plan + loop) ⇄ brain.py → Ollama → Qwen
                                  │
                                  ├── tools.py   (safe file + run tools, inside workspace/)
                                  └── memory.py  (JSON files in projects/)
config.py = every setting.   logs/agent.log = what happened.
```

### What each file does
| File | Purpose |
|---|---|
| `config.py` | URL, model name, folders, timeout (15s), max repairs (3), memory limits, logging |
| `brain.py` | Sends messages to `http://localhost:11434/api/chat`, asks for JSON, cleans/repairs the reply, trims long history, reports connection problems clearly |
| `agent.py` | The decision loop: plan → choose a tool → run → observe → fix errors → finish |
| `tools.py` | The only things the AI can do: create/read/edit files, list, make folders, syntax check, run Python, inspect project |
| `memory.py` | Saves chat, finished tasks and project info as JSON, with size limits |
| `app.py` | The dashboard |
| `tests/` | 31 automated tests |

### How the AI talks to Ollama
`brain.py` builds a JSON request (`model`, `messages`, `format: "json"`, `num_ctx`, low temperature)
and POSTs it with Python's built-in `urllib`. Ollama replies with the model's text. The brain
strips `<think>` blocks and code fences, parses the JSON, and asks again (twice at most) if the
JSON is broken. Old messages are trimmed so the prompt stays small for 16 GB RAM.

### How the agent decides things
1. **Plan:** the model returns `{"project_name": ..., "plan": [...]}`.
2. **Loop:** each reply is ONE JSON action: `{"tool": "create_file", "args": {...}}`.
3. The agent checks the tool name against a fixed whitelist, runs it, and sends the result back.
4. `finish` ends the task. A hard limit of 15 steps prevents endless loops.

### Tool calling and safety
The model never runs commands itself — it only *asks* for a tool. `tools.py` then:
- resolves every path and blocks anything outside `workspace/` (`../`, `C:\...`, `/etc/...`),
- never runs shell commands, never installs packages, has no delete tool,
- refuses to overwrite/edit your existing files unless you tick the sidebar checkbox
  (files the agent created in the same task can be edited freely),
- asks confirmation before running code that uses `pip install`, `subprocess`, `os.system`
  or file deletion (blocked by default),
- runs programs with `subprocess.run([python, file], timeout=15)`, no keyboard input.

### Automatic debugging
After writing a `.py` file the agent runs a syntax check automatically. When a run or check
fails, the error text goes back to the model with "repair attempt N of 3". The model usually
answers with a small `edit_file`, and the agent re-runs the program. The 4th failure stops the
task, and the result honestly says it failed.

### Memory
`projects/conversation.json` (last 60 messages), `tasks.json` (last 100 tasks),
`projects.json` (last 50 projects). Writes are atomic and a corrupt file is backed up and reset.
The last 3 tasks are given to the model as background.

## 4. Troubleshooting
| Problem | Fix |
|---|---|
| "Cannot reach Ollama" | Start Ollama (`ollama serve`) and click **Re-check Ollama** |
| "model not installed" | `ollama pull qwen3.5:4b`, or set `$env:PRADY_MODEL` to the tag from `ollama list` |
| Very slow replies | Close other programs; use short tasks; raise `REQUEST_TIMEOUT` in `config.py` |
| "model kept returning invalid JSON" | Retry with a simpler instruction; small models sometimes slip |
| `Activate.ps1 cannot be loaded` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `streamlit` not recognised | Activate the venv, or run `python -m streamlit run app.py` |
| Port busy | `streamlit run app.py --server.port 8502` |
| Existing file not overwritten | That is the safety feature; tick the sidebar checkbox if you really want it |

## 5. What was verified (see final report) and limitations
Verified without a real model: all 31 tests, Streamlit launch, the HTTP layer against a mock
Ollama server, and a full calculator run including an automatic repair. **Not verifiable outside your
laptop:** the real Qwen 3.5 4B's answers — run the dashboard once to confirm.
The dangerous-code check is a pattern-based safeguard, not a full sandbox.
