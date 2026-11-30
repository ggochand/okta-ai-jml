import json
import os
import requests
from dotenv import load_dotenv

# 1. Load secrets from .env
load_dotenv()

OKTA_DOMAIN = (os.getenv("OKTA_DOMAIN") or "").strip().rstrip("/")
OKTA_TOKEN = (os.getenv("OKTA_API_TOKEN") or "").strip()

if not OKTA_DOMAIN or not OKTA_TOKEN:
    raise ValueError("Missing OKTA_DOMAIN or OKTA_API_TOKEN in .env file!")

# Okta API requests require these headers
HEADERS = {
    "Authorization": f"SSWS {OKTA_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}


def search_users(query: str) -> list[dict]:
    """READ: Search Okta users by first name, last name, or email."""
    r = requests.get(
        f"{OKTA_DOMAIN}/api/v1/users",
        params={"q": query, "limit": 5},
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()
    return [
        {
            "id": u["id"],
            "status": u["status"],
            "login": u["profile"].get("login"),
            "firstName": u["profile"].get("firstName"),
            "lastName": u["profile"].get("lastName"),
            "department": u["profile"].get("department"),
            "title": u["profile"].get("title"),
        }
        for u in r.json()
    ]


def get_user_groups(user_id: str) -> list[dict]:
    """READ: List all groups a user currently belongs to."""
    r = requests.get(
        f"{OKTA_DOMAIN}/api/v1/users/{user_id}/groups",
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()
    return [
        {"id": g["id"], "name": g["profile"]["name"], "type": g["type"]}
        for g in r.json()
    ]


def find_group_id(group_name: str) -> str | None:
    """HELPER: Convert an Okta group name (like 'Security-Analysts') into its Okta group ID."""
    r = requests.get(
        f"{OKTA_DOMAIN}/api/v1/groups",
        params={"q": group_name, "limit": 10},
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()
    for g in r.json():
        if g["profile"]["name"].lower() == group_name.lower():
            return g["id"]
    return None


def create_joiner(first_name: str, last_name: str, email: str, department: str, title: str) -> dict:
    """JOINER: Create and immediately activate a new user in Okta."""
    payload = {
        "profile": {
            "firstName": first_name,
            "lastName": last_name,
            "email": email,
            "login": email,
            "department": department,
            "title": title,
        }
    }
    r = requests.post(
        f"{OKTA_DOMAIN}/api/v1/users",
        params={"activate": "true"},
        json=payload,
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()
    return r.json()


def update_mover(
    user_id: str,
    new_department: str,
    new_title: str,
    add_group: str = "",
    remove_group: str = "",
) -> dict:
    """MOVER: Partial profile update (Okta uses POST, not PATCH) + swap groups."""
    r = requests.post(
        f"{OKTA_DOMAIN}/api/v1/users/{user_id}",
        json={"profile": {"department": new_department, "title": new_title}},
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()

    if add_group:
        gid = find_group_id(add_group)
        if gid:
            requests.put(
                f"{OKTA_DOMAIN}/api/v1/groups/{gid}/users/{user_id}",
                headers=HEADERS,
                timeout=15,
            ).raise_for_status()

    if remove_group:
        gid = find_group_id(remove_group)
        if gid:
            requests.delete(
                f"{OKTA_DOMAIN}/api/v1/groups/{gid}/users/{user_id}",
                headers=HEADERS,
                timeout=15,
            ).raise_for_status()

    return r.json()


def offboard_leaver(user_id: str) -> str:
    """LEAVER: Revoke active sessions & OAuth tokens first, then deactivate user."""
    requests.delete(
        f"{OKTA_DOMAIN}/api/v1/users/{user_id}/sessions",
        params={"oauthTokens": "true"},
        headers=HEADERS,
        timeout=15,
    ).raise_for_status()

    requests.post(
        f"{OKTA_DOMAIN}/api/v1/users/{user_id}/lifecycle/deactivate",
        headers=HEADERS,
        timeout=15,
    ).raise_for_status()

    return "User sessions revoked and account deactivated."


def get_audit_logs(query: str) -> list[dict]:
    """AUDIT: Fetch recent Okta System Log events matching a user or keyword."""
    r = requests.get(
        f"{OKTA_DOMAIN}/api/v1/logs",
        params={"q": query, "limit": 5},
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()
    return [
        {
            "published": e.get("published"),
            "eventType": e.get("eventType"),
            "displayMessage": e.get("displayMessage"),
            "actor": e.get("actor", {}).get("alternateId"),
        }
        for e in r.json()
    ]


if __name__ == "__main__":
    print("1. Testing Okta connection by searching for 'John'...")
    users = search_users("John")
    print(json.dumps(users, indent=2))

    print("\n2. Testing Group lookup for 'Engineering-Devs'...")
    print("Engineering-Devs ID:", find_group_id("Engineering-Devs"))
    print("Security-Analysts ID:", find_group_id("Security-Analysts"))