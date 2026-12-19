"""
config.py - ONE place for every setting in Prady AI Developer.

Change a value here (or set the matching environment variable) and the whole
application follows. Nothing else in the project hard-codes these values.
"""
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ---------- Folders ----------
BASE_DIR = Path(__file__).resolve().parent
WORKSPACE_DIR = BASE_DIR / "workspace"   # the ONLY place the agent may touch
PROJECTS_DIR = BASE_DIR / "projects"     # JSON memory lives here
LOGS_DIR = BASE_DIR / "logs"

# ---------- Ollama / model ----------
OLLAMA_BASE_URL = os.environ.get("PRADY_OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_CHAT_URL = OLLAMA_BASE_URL + "/api/chat"
OLLAMA_TAGS_URL = OLLAMA_BASE_URL + "/api/tags"
# The exact tag can differ on your machine. Run `ollama list` and, if needed,
# set it in PowerShell:  $env:PRADY_MODEL = "your-model-tag"
MODEL_NAME = os.environ.get("PRADY_MODEL", "qwen3.5:4b")
MODEL_TEMPERATURE = 0.2          # low = more predictable code
MODEL_CONTEXT_TOKENS = 8192      # num_ctx sent to Ollama (safe for 16 GB RAM)
MAX_CONTEXT_CHARS = 14000        # we trim chat history to roughly this size
REQUEST_TIMEOUT = 300            # seconds to wait for one model reply (CPU can be slow)
JSON_RETRIES = 2                 # extra tries when the model returns broken JSON

# ---------- Agent behaviour ----------
EXECUTION_TIMEOUT = 15           # seconds a generated program may run
MAX_REPAIR_ATTEMPTS = 3          # automatic fix attempts per task
MAX_AGENT_STEPS = 15             # hard cap on tool calls per task
MAX_FILE_BYTES = 200_000         # largest file the agent may write
MAX_OUTPUT_CHARS = 4000          # terminal output kept per run

# ---------- Memory ----------
CONVERSATION_FILE = PROJECTS_DIR / "conversation.json"
TASKS_FILE = PROJECTS_DIR / "tasks.json"
PROJECTS_FILE = PROJECTS_DIR / "projects.json"
MAX_CONVERSATION_MESSAGES = 60
MAX_TASKS = 100
MAX_PROJECTS = 50

# ---------- Logging ----------
LOG_FILE = LOGS_DIR / "agent.log"
LOG_LEVEL = logging.INFO


def ensure_directories() -> None:
    """Create the folders the app needs (safe to call many times)."""
    for folder in (WORKSPACE_DIR, PROJECTS_DIR, LOGS_DIR):
        folder.mkdir(parents=True, exist_ok=True)


def setup_logging() -> None:
    """Send log messages to logs/agent.log (added only once)."""
    ensure_directories()
    root = logging.getLogger("prady")
    if root.handlers:
        return
    root.setLevel(LOG_LEVEL)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=500_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    root.addHandler(handler)
