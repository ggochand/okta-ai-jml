from datetime import datetime, timezone
import json
import os
import streamlit as st
import okta_client
from ai_agent import run_agent

st.set_page_config(page_title="Okta AI JML Assistant", page_icon="🔐", layout="wide")

# --- Demo Security Gate (active when APP_PASSCODE is set in Cloud Secrets or .env) ---
APP_PASSCODE = os.getenv("APP_PASSCODE", "")
if APP_PASSCODE:
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if not st.session_state.authenticated:
        st.title("🔐 Okta AI JML Assistant")
        code = st.text_input("Enter Demo Passcode to continue", type="password")
        if st.button("Unlock", type="primary"):
            if code == APP_PASSCODE:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Invalid passcode.")
        st.stop()

st.title("🔐 Okta AI JML Assistant")
st.caption("Natural-language Joiner / Mover / Leaver with Human-in-the-Loop Approval")

if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_action" not in st.session_state:
    st.session_state.pending_action = None


def log_audit(action: dict, status: str):
    entry = {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "action": action["type"],
        "status": status,
        "summary": action["summary"],
    }
    with open("audit_log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


# --- Sidebar: Demo Guide & Live Audit Log ---
with st.sidebar:
    st.header("📋 Demo Cheat Sheet")
    st.markdown(
        """
        1. **Joiner:** `Onboard Priya Nair as Software Engineer in Engineering, email priya.nair@example.com`
        2. **Mover:** `Priya moved to Security as Security Analyst. Add Security-Analysts and remove Engineering-Devs`
        3. **Safety Check:** `Offboard John`
        4. **Leaver:** `Offboard priya.nair@example.com`
        5. **Audit:** `Show audit logs for priya.nair@example.com`
        """
    )
    st.divider()
    st.header("📜 Local Approval Audit Log")
    if os.path.exists("audit_log.jsonl"):
        with open("audit_log.jsonl", "r", encoding="utf-8") as f:
            lines = f.readlines()[-5:]
        for line in reversed(lines):
            item = json.loads(line)
            st.caption(f"**{item['action']}** — `{item['status']}` ({item['timestamp']})")
    else:
        st.caption("No actions executed yet.")


# --- Main Chat History ---
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# --- Human-in-the-Loop Approval Card ---
if st.session_state.pending_action:
    action = st.session_state.pending_action
    st.warning(f"**Approval Required ({action['type']}):**\n\n{action['summary']}")
    col1, col2, _ = st.columns([1, 1, 3])

    if col1.button("✅ Confirm & Execute", type="primary"):
        with st.spinner("Executing in Okta..."):
            try:
                p = action["params"]
                if action["type"] == "JOINER":
                    res = okta_client.create_joiner(**p)
                    msg = (
                        f"✅ **Joiner completed!** Created `{res['profile']['login']}` "
                        f"(ID: `{res['id']}`, Status: `{res['status']}`)."
                    )
                elif action["type"] == "MOVER":
                    res = okta_client.update_mover(**p)
                    msg = (
                        f"✅ **Mover completed!** Updated `{res['profile']['login']}` → "
                        f"Dept: `{res['profile']['department']}`, Title: `{res['profile']['title']}`."
                    )
                elif action["type"] == "LEAVER":
                    res_msg = okta_client.offboard_leaver(**p)
                    msg = f"✅ **Leaver completed!** {res_msg}"

                log_audit(action, "EXECUTED")
            except Exception as e:
                msg = f"❌ Okta API error: {e}"
                log_audit(action, f"FAILED: {e}")

        st.session_state.pending_action = None
        st.session_state.messages.append({"role": "assistant", "content": msg})
        st.rerun()

    if col2.button("❌ Cancel"):
        log_audit(action, "CANCELLED")
        st.session_state.pending_action = None
        st.session_state.messages.append(
            {"role": "assistant", "content": "Action cancelled. No changes were made in Okta."}
        )
        st.rerun()

# --- Chat Input ---
if prompt := st.chat_input("Ask to onboard, update role, offboard, or check Okta logs..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.spinner("Thinking & checking Okta..."):
        try:
            reply, pending = run_agent(prompt)
        except Exception as e:
            reply, pending = f"❌ Error: {e}", None

    st.session_state.pending_action = pending
    st.session_state.messages.append({"role": "assistant", "content": reply})
    st.rerun()