"""
app.py - the Streamlit dashboard.   Start it with:   streamlit run app.py
"""
import streamlit as st

import config
from agent import Agent
from brain import Brain
from memory import Memory
from tools import Tools

config.ensure_directories()
config.setup_logging()

st.set_page_config(page_title="Prady AI Developer", page_icon="🤖", layout="wide")

st.markdown("""
<style>
.hero {padding: 1.2rem 1.5rem; border-radius: 14px; margin-bottom: 1rem;
       background: linear-gradient(135deg, #1b1f3b 0%, #2b1f55 55%, #3a2a7a 100%);
       border: 1px solid #3a3f66;}
.hero h1 {margin: 0; font-size: 2.1rem; letter-spacing: 2px; color: #fff;}
.hero p {margin: .2rem 0 0 0; color: #b9bfe6; font-size: 1.05rem;}
div[data-testid="stMetric"] {background: #161B26; border: 1px solid #262c3d;
       padding: .6rem .9rem; border-radius: 10px;}
</style>
<div class="hero"><h1>PRADY AI DEVELOPER</h1>
<p>Your Personal AI Software Development Agent</p></div>
""", unsafe_allow_html=True)

ICONS = {"status": "⏳", "plan": "🗺️", "tool_call": "🔧", "tool_result": "✅",
         "error": "❌", "repair": "🔁", "final": "🏁"}
LANGS = {".py": "python", ".html": "html", ".css": "css", ".js": "javascript",
         ".json": "json", ".md": "markdown", ".txt": "text"}

# ---------- session state ----------
ss = st.session_state
ss.setdefault("memory", Memory())
ss.setdefault("last_result", None)
ss.setdefault("allow_overwrite", False)
if "ollama" not in ss:
    ss.ollama = Brain().check()

memory: Memory = ss.memory
tools = Tools(confirm=lambda message: ss.allow_overwrite)

# ---------- sidebar ----------
with st.sidebar:
    st.header("⚙️ Control panel")
    ok, msg = ss.ollama
    (st.success if ok else st.error)(msg)
    if st.button("🔄 Re-check Ollama", use_container_width=True):
        ss.ollama = Brain().check()
        st.rerun()
    st.checkbox("Allow overwriting / editing my existing files", key="allow_overwrite",
                help="Off by default. The agent can always edit files it creates itself.")
    st.subheader("📂 Workspace")
    info = tools.workspace_info()
    st.caption(f"Path: `{info['path']}`")
    st.write(f"{info['files']} file(s), {info['bytes'] / 1024:.1f} KB")
    st.caption(f"Timeout: {config.EXECUTION_TIMEOUT}s per run · "
               f"Max auto-repairs: {config.MAX_REPAIR_ATTEMPTS}")
    if st.button("🗑️ Clear conversation", use_container_width=True):
        memory.clear_conversation()
        ss.last_result = None
        st.rerun()

# ---------- top metrics ----------
c1, c2, c3, c4 = st.columns(4)
c1.metric("Model", config.MODEL_NAME)
c2.metric("Ollama", "Online" if ok else "Offline")
c3.metric("Workspace files", info["files"])
c4.metric("Tasks done", len(memory.get_tasks()))

prompt = st.chat_input("Tell Prady what to build, fix or explain...")

tab_chat, tab_files, tab_term, tab_hist = st.tabs(
    ["💬 Chat", "📁 Files & Code", "🖥️ Terminal & Errors", "🕘 Task History"])

# ---------- chat ----------
with tab_chat:
    history = memory.get_conversation(30)
    if not history:
        st.info("Try: *Create a Python calculator*, *Build a student management system*, "
                "*Fix errors in my code*, or *Explain what calculator.py does*.")
    for m in history:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            status = st.status("Prady is working...", expanded=True)

            def on_event(ev):
                status.write(f"{ICONS.get(ev['type'], '•')} {ev['message']}")

            agent = Agent(Brain(), tools, memory)
            result = agent.run(prompt, on_event=on_event)
            status.update(label="Task finished" if result["success"] else "Task stopped with problems",
                          state="complete" if result["success"] else "error", expanded=False)
            st.markdown(result["summary"])
            if result["files"]:
                st.caption("Files: " + ", ".join(f"`{f}`" for f in result["files"]))
        ss.last_result = result

# ---------- files ----------
with tab_files:
    files = tools.workspace_files()
    if not files:
        st.info("No files yet. Ask Prady to build something!")
    else:
        default = ss.last_result["files"][0] if ss.last_result and ss.last_result["files"] else files[0]
        choice = st.selectbox("Generated files", files, index=files.index(default) if default in files else 0)
        suffix = "." + choice.rsplit(".", 1)[-1] if "." in choice else ""
        st.code(tools.read_text_full(choice), language=LANGS.get(suffix, "text"), line_numbers=True)

# ---------- terminal & errors ----------
with tab_term:
    res = ss.last_result
    if not res:
        st.info("Run a task to see terminal output and errors here.")
    else:
        (st.success if res["success"] else st.error)(
            f"Status: {'success' if res['success'] else 'stopped with problems'} · "
            f"{res['steps']} step(s) · {res['repairs']} repair attempt(s)")
        st.subheader("Terminal output")
        if not res["runs"]:
            st.caption("No programs were run in this task.")
        for run in res["runs"]:
            st.markdown(f"**$ {run['command']}** — exit code `{run['returncode']}`")
            st.code(run["stdout"] or "(no output)", language="text")
            if run["stderr"]:
                st.code(run["stderr"], language="text")
        st.subheader("Error messages")
        if res["errors"]:
            for e in res["errors"]:
                st.code(e, language="text")
        else:
            st.caption("No errors. 🎉")
        with st.expander("Full agent log"):
            for ev in res["events"]:
                st.write(f"{ICONS.get(ev['type'], '•')} {ev['message']}")

# ---------- history ----------
with tab_hist:
    tasks = list(reversed(memory.get_tasks()))
    if not tasks:
        st.info("No finished tasks yet.")
    for t in tasks:
        icon = "✅" if t.get("status") == "success" else "⚠️"
        with st.expander(f"{icon} {t['time'].replace('T', ' ')} — {t['task'][:70]}"):
            st.write(t.get("summary", ""))
            st.caption(f"Project: {t.get('project')} · Files: {', '.join(t.get('files', [])) or 'none'} · "
                       f"Repairs: {t.get('repairs', 0)}")
