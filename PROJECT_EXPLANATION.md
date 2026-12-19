# Prady AI Developer — Project Explanation (for demonstration and viva)

## 1. Introduction
Prady AI Developer is an autonomous AI coding agent. The user describes software in plain English;
the agent plans the work, writes code files, runs them, detects errors and corrects them. It runs
fully offline on a normal laptop using a small open model (Qwen 3.5 4B) served by Ollama.

## 2. Problem statement
Beginners struggle to turn an idea into working code, and most AI coding assistants need paid
subscriptions, internet access, or upload code to the cloud. Chat-only assistants also stop at
*giving* code: the user must copy, run and debug it manually.

## 3. Objectives
- Build a free, local coding agent that completes the write → run → fix cycle.
- Keep it safe: restrict all actions to one workspace folder.
- Provide a beginner-friendly dashboard.
- Remember past tasks using JSON files.
- Keep the code simple enough to explain line by line.

## 4. Existing system limitations
- Cloud assistants: cost, privacy, internet dependence, usage limits.
- Plain chatbots: no execution, no file creation, no automatic error feedback.
- Large agent frameworks: heavy dependencies, complex, run commands with broad permissions.

## 5. Proposed system
A controlled agent loop with a small local LLM. The model only *proposes* actions as JSON; a
Python program validates and executes them through a fixed set of safe tools, then feeds results back.

## 6. Architecture
```
User → Streamlit UI → Agent ⇄ Brain → Ollama (Qwen 3.5 4B)
                        ├── Tools (workspace sandbox, subprocess with timeout)
                        └── Memory (JSON)
```

## 7. Technology stack
Python 3, Ollama + Qwen 3.5 4B, Streamlit, `urllib` (HTTP), `pathlib`, `subprocess`, `json`,
`unittest`, `logging`. Only one third-party package (Streamlit).

## 8. Modules
- **config.py** – central settings.
- **brain.py** – model connection, JSON extraction, retry, context trimming.
- **agent.py** – planning and tool-calling loop, repair counter.
- **tools.py** – file/run tools with path and danger checks.
- **memory.py** – conversation, task and project storage with limits.
- **app.py** – dashboard (chat, files, terminal, history).
- **tests/** – automated tests for tools, memory, brain helpers, HTTP layer and agent loop.

## 9. Workflow
1. User enters an instruction. 2. Agent asks the model for a plan. 3. Model picks one tool at a time.
4. Agent validates and runs the tool. 5. Result (or error) returns to the model.
6. On error, up to 3 repair attempts. 7. Model calls `finish`. 8. Result saved to memory and shown.

## 10. Advantages
Free, private, offline, safe by design, transparent (every step is shown), small and explainable,
tested, and configurable (any Ollama model).

## 11. Limitations
- A 4B model is weaker than large cloud models; complex projects may fail or need retries.
- Replies can be slow on CPU-only laptops.
- Dangerous-code detection uses patterns and is not a true sandbox.
- Only Python programs are executed (other files such as HTML can be created, not run).
- Context is trimmed, so very long tasks lose detail.

## 12. Future enhancements
Run tests in a locked-down container, streaming model output, support for more languages,
a "review my code" mode, retrieval over larger codebases, voice input, and per-project settings.

## 13. Conclusion
The project shows that a useful coding agent can be built with a small local model, standard
Python and strict safety rules. The key idea is separation: the AI *decides*, ordinary
code *acts*, and the loop *observes and corrects*.
