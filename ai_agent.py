import json
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
import okta_client

# Ensure GEMINI_API_KEY is loaded from .env before initializing the client
load_dotenv()
client = genai.Client()

FALLBACK_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.7-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
]

SYSTEM_PROMPT = """
You are an Identity & Access Management (JML) assistant for an Okta tenant.
Rules:
1. Always look up users with `tool_search_users` before proposing a Mover or Leaver action.
2. If more than 1 user matches a name, STOP and ask the user to clarify which email/login they mean.
3. For Joiner, Mover, or Leaver requests, NEVER claim the change is done yet—call the appropriate `tool_propose_*` tool and tell the user to click Confirm.
4. For audit or status questions, use `tool_search_users`, `tool_get_user_groups`, or `tool_get_audit_logs`.
"""


def generate_with_fallback(contents, config):
    """Try models in order; if one fails (404/429/503), move it to the back."""
    last_error = None
    for model_name in list(FALLBACK_MODELS):
        try:
            print(f"[AI] Calling {model_name}...")
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
        except errors.APIError as e:
            if getattr(e, "code", None) in (404, 429, 503):
                print(f"[AI] {model_name} failed ({e.code}), switching...")
                FALLBACK_MODELS.remove(model_name)
                FALLBACK_MODELS.append(model_name)
                last_error = e
                continue
            raise
    raise last_error


def run_agent(user_message: str) -> tuple[str, dict | None]:
    """
    Sends the user's message to Gemini with manual tool calling.
    Returns: (reply_text, pending_action_or_None)
    """
    pending_action = None

    def tool_search_users(query: str) -> str:
        """Search Okta users by first name, last name, or email."""
        return json.dumps(okta_client.search_users(query))

    def tool_get_user_groups(user_id: str) -> str:
        """Get current Okta groups for a specific user_id."""
        return json.dumps(okta_client.get_user_groups(user_id))

    def tool_get_audit_logs(query: str) -> str:
        """Search recent Okta System Log events for a user email or keyword."""
        return json.dumps(okta_client.get_audit_logs(query))

    def tool_propose_joiner(
        first_name: str, last_name: str, email: str, department: str, title: str
    ) -> str:
        """Prepare a Joiner onboarding proposal (does NOT create the user yet)."""
        nonlocal pending_action
        existing = okta_client.search_users(email)
        if existing:
            return json.dumps({"error": f"User already exists with email {email}"})

        pending_action = {
            "type": "JOINER",
            "summary": (
                f"Create & activate **{first_name} {last_name}** (`{email}`) "
                f"| Dept: `{department}` | Title: `{title}`"
            ),
            "params": {
                "first_name": first_name,
                "last_name": last_name,
                "email": email,
                "department": department,
                "title": title,
            },
        }
        return json.dumps({"status": "proposal_ready", "details": pending_action["summary"]})

    def tool_propose_mover(
        user_id: str,
        user_email: str,
        new_department: str,
        new_title: str,
        add_group: str = "",
        remove_group: str = "",
    ) -> str:
        """Prepare a Mover role/department/group update proposal (does NOT modify Okta yet)."""
        nonlocal pending_action
        pending_action = {
            "type": "MOVER",
            "summary": (
                f"Update **{user_email}** → Dept: `{new_department}`, Title: `{new_title}` "
                f"| +Group: `{add_group or 'None'}` | -Group: `{remove_group or 'None'}`"
            ),
            "params": {
                "user_id": user_id,
                "new_department": new_department,
                "new_title": new_title,
                "add_group": add_group,
                "remove_group": remove_group,
            },
        }
        return json.dumps({"status": "proposal_ready", "details": pending_action["summary"]})

    def tool_propose_leaver(user_id: str, user_email: str) -> str:
        """Prepare a Leaver offboarding proposal (does NOT deactivate yet)."""
        nonlocal pending_action
        pending_action = {
            "type": "LEAVER",
            "summary": (
                f"⚠️ OFFBOARD **{user_email}** (`{user_id}`): "
                "Revoke all sessions/tokens and DEACTIVATE account."
            ),
            "params": {"user_id": user_id},
        }
        return json.dumps({"status": "proposal_ready", "details": pending_action["summary"]})

    tools_map = {
        "tool_search_users": tool_search_users,
        "tool_get_user_groups": tool_get_user_groups,
        "tool_get_audit_logs": tool_get_audit_logs,
        "tool_propose_joiner": tool_propose_joiner,
        "tool_propose_mover": tool_propose_mover,
        "tool_propose_leaver": tool_propose_leaver,
    }

    contents = [types.Content(role="user", parts=[types.Part.from_text(text=user_message)])]
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=list(tools_map.values()),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.0,
    )

    for _ in range(4):
        response = generate_with_fallback(contents, config)

        if not response.function_calls:
            return response.text or "Done.", pending_action

        contents.append(response.candidates[0].content)

        result_parts = []
        for call in response.function_calls:
            fn = tools_map.get(call.name)
            output = fn(**(call.args or {})) if fn else json.dumps({"error": f"Unknown tool: {call.name}"})
            result_parts.append(
                types.Part.from_function_response(name=call.name, response={"result": output})
            )
        contents.append(types.Content(role="user", parts=result_parts))

    return "Could not complete request within step limit.", pending_action


if __name__ == "__main__":
    print("--- Test 1: Ambiguity check ---")
    reply1, pending1 = run_agent("Offboard John")
    print("AI:", reply1)
    print("Pending:", pending1)

    print("\n--- Test 2: Joiner proposal (safe dry-run) ---")
    reply2, pending2 = run_agent(
        "Onboard Priya Nair as Software Engineer in Engineering, email priya.nair@example.com"
    )
    print("AI:", reply2)
    print("Pending:", json.dumps(pending2, indent=2))