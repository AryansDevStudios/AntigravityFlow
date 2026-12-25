"""
AntigravityFlow - Quota & Allowance Service
============================================
Fetches live quota consumption from Antigravity Language Server:
POST /exa.language_server_pb.LanguageServerService/RetrieveUserQuotaSummary
POST /exa.language_server_pb.LanguageServerService/GetUserStatus

Computes approximate remaining word allowances, hours of speech remaining,
weekly and 5-hour rolling limits, with plan-aware projections (Free, Pro, Ultra).
"""

import http.client
import json
import ssl
import sys
import time
from datetime import datetime
import llm_refiner
import db

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

def _cached_quota_response(expected_email: str = ""):
    cached = db.get_user_profile()
    if not cached or cached.get("signed_out"):
        return None
    u_name = cached.get("user_name", "") or cached.get("name", "")
    u_email = cached.get("user_email", "") or cached.get("email", "")
    p_name = cached.get("plan_name", "") or cached.get("planName", "")
    p_badge = cached.get("plan_badge", "") or cached.get("planBadge", "")
    if not (u_name or u_email or p_name or p_badge):
        return None
    if expected_email and u_email and u_email.strip().lower() != expected_email.strip().lower():
        return None
    return {
        "success": True,
        "authenticated": True,
        "loggedOut": False,
        "cached": True,
        "user": {
            "name": u_name,
            "email": u_email,
            "planName": p_name,
            "planBadge": p_badge,
            "availablePromptCredits": cached.get("availablePromptCredits", 0),
            "availableFlowCredits": cached.get("availableFlowCredits", 0)
        },
        "gemini": {
            "weeklyPercentRemaining": float(cached.get("weekly_percent", 100.0)),
            "fiveHourPercentRemaining": float(cached.get("five_hour_percent", 100.0)),
            "weeklyResetHuman": cached.get("weekly_reset", "Active"),
            "fiveHourResetHuman": cached.get("five_hour_reset", "Active")
        },
        "thirdParty": {
            "weeklyPercentRemaining": float(cached.get("tp_weekly_percent", 100.0)),
            "fiveHourPercentRemaining": float(cached.get("tp_five_hour_percent", 100.0)),
            "weeklyResetHuman": cached.get("tp_weekly_reset", "Active"),
            "fiveHourResetHuman": cached.get("tp_five_hour_reset", "Active")
        }
    }


def _signed_out_quota_response(installed: bool = True, reason: str = "") -> dict:
    """Clean logged-out payload with zero stale user identity or quota carryover."""
    return {
        "success": True,
        "authenticated": False,
        "loggedOut": True,
        "installed": bool(installed),
        "error": reason or "Signed out of Google Antigravity.",
        "user": {
            "name": "",
            "email": "",
            "planName": "",
            "planBadge": "Signed Out",
            "tierKey": "signed_out",
            "availablePromptCredits": 0,
            "availableFlowCredits": 0,
        },
        "gemini": {
            "weeklyPercentRemaining": 0.0,
            "weeklyPercentUsed": 0.0,
            "weeklyResetHuman": "Sign in required",
            "weeklyResetTime": "",
            "weeklyDescription": "Sign in to your Google account inside Antigravity to view live quota and use AI models.",
            "fiveHourPercentRemaining": 0.0,
            "fiveHourPercentUsed": 0.0,
            "fiveHourResetHuman": "Sign in required",
            "fiveHourResetTime": "",
            "fiveHourDescription": "No active Antigravity session detected.",
        },
        "thirdParty": {
            "weeklyPercentRemaining": 0.0,
            "weeklyPercentUsed": 0.0,
            "weeklyResetHuman": "Unavailable",
            "weeklyResetTime": "",
            "weeklyDescription": "",
            "fiveHourPercentRemaining": 0.0,
            "fiveHourPercentUsed": 0.0,
            "fiveHourResetHuman": "Unavailable",
            "fiveHourResetTime": "",
            "fiveHourDescription": "",
        },
        "rawGroups": {},
    }

# Word allowances approximations based on model token weights and tier capacities
PLAN_SPECS = {
    "free": {
        "name": "Free",
        "badge": "Free Tier",
        "weekly_words": 15000,
        "five_hour_words": 2500,
        "description": "Starter allowance for casual dictation."
    },
    "pro": {
        "name": "Pro",
        "badge": "Pro Plan (Active)",
        "weekly_words": 150000,
        "five_hour_words": 25000,
        "description": "High-capacity allowance for power users and developers."
    },
    "ultra": {
        "name": "Ultra",
        "badge": "Ultra Unlimited",
        "weekly_words": 600000,
        "five_hour_words": 80000,
        "description": "Maximum capacity for enterprise and heavy generative tasks."
    }
}

def format_relative_time(iso_time_str: str) -> str:
    """Converts ISO resetTime into a clean relative countdown string."""
    if not iso_time_str:
        return "Soon"
    try:
        clean_iso = iso_time_str.replace("Z", "+00:00")
        target_dt = datetime.fromisoformat(clean_iso)
        now_dt = datetime.now(target_dt.tzinfo)
        diff = target_dt - now_dt
        total_seconds = int(diff.total_seconds())
        if total_seconds <= 0:
            return "Refreshing now"
        days = total_seconds // 86400
        hours = (total_seconds % 86400) // 3600
        minutes = (total_seconds % 3600) // 60
        parts = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0:
            parts.append(f"{hours}h")
        if minutes > 0 and days == 0:
            parts.append(f"{minutes}m")
        return "in " + " ".join(parts) if parts else "in < 1m"
    except Exception:
        return iso_time_str

def get_quota_summary() -> dict:
    """Queries live Antigravity Language Server and returns structured quota and word remaining metrics.
    Wipes stale identity/quota caches immediately if signed out or switched to another account."""
    auth_state = llm_refiner.get_antigravity_auth_status(allow_start=True)
    if not auth_state.get("installed"):
        db.clear_user_profile()
        return _signed_out_quota_response(installed=False, reason="Google Antigravity is not installed.")
    if auth_state.get("logged_out"):
        db.clear_user_profile()
        return _signed_out_quota_response(installed=True, reason="You are signed out of Google Antigravity.")

    local_email = (auth_state.get("email") or "").strip()
    local_name = (auth_state.get("name") or "").strip()

    try:
        port, csrf_token = llm_refiner.discover_server()
    except Exception as e:
        if "signed out" in str(e).lower():
            db.clear_user_profile()
            return _signed_out_quota_response(installed=True, reason=str(e))
        cached_resp = _cached_quota_response(expected_email=local_email)
        if cached_resp:
            return cached_resp
        if local_email:
            db.clear_user_profile()
            return {
                **_signed_out_quota_response(installed=True, reason="Antigravity Language Server offline; syncing account..."),
                "authenticated": True,
                "loggedOut": False,
                "user": {
                    "name": local_name or local_email,
                    "email": local_email,
                    "planName": "",
                    "planBadge": "Syncing...",
                    "tierKey": "syncing",
                    "availablePromptCredits": 0,
                    "availableFlowCredits": 0,
                },
            }
        return {"success": False, "error": f"Language server offline: {e}"}

    # Verify live auth directly on connected LS before trusting cached or default fields
    live_auth = llm_refiner._probe_live_auth_on_server(port, csrf_token, timeout=2.0)
    if live_auth.get("reachable") and not live_auth.get("authenticated"):
        db.clear_user_profile()
        return _signed_out_quota_response(installed=True, reason="No active Antigravity sign-in session.")

    # 1. Retrieve User Quota Summary (reuses keep-alive TLS pool)
    quota_raw = None
    try:
        ok_q, _gs_q, q_parsed = llm_refiner._post_grpc_json(port, csrf_token, "RetrieveUserQuotaSummary", {}, timeout=3.0)
        if ok_q and isinstance(q_parsed, dict):
            resp_obj = q_parsed.get("response")
            if isinstance(resp_obj, dict):
                quota_raw = resp_obj
            elif isinstance(q_parsed.get("groups"), list):
                quota_raw = q_parsed
    except Exception as e:
        print(f"[QuotaService] RetrieveUserQuotaSummary error: {e}", file=sys.stderr)

    # 2. Retrieve User Status & Plan
    user_status = live_auth.get("user_status") or {}
    if not user_status:
        try:
            ok_u, _gs_u, u_parsed = llm_refiner._post_grpc_json(port, csrf_token, "GetUserStatus", {}, timeout=3.0)
            if ok_u and isinstance(u_parsed, dict):
                user_status = u_parsed.get("userStatus", {}) or {}
        except Exception as e:
            print(f"[QuotaService] GetUserStatus error: {e}", file=sys.stderr)

    user_name = (user_status.get("name") or "").strip()
    user_email = (user_status.get("email") or "").strip()
    if not (user_name or user_email):
        # Empty userStatus means session is logged out or unauthenticated
        db.clear_user_profile()
        return _signed_out_quota_response(installed=True, reason="No active Antigravity account session.")

    plan_info = (user_status.get("planStatus") or {}).get("planInfo") or {}
    raw_plan = plan_info.get("planName") or "Free"
    plan_name = raw_plan.capitalize()

    if quota_raw is None and not user_status:
        cached_resp = _cached_quota_response(expected_email=user_email or local_email)
        if cached_resp:
            return cached_resp

    detected_plan_key = "pro"
    lower_plan = plan_name.lower()
    if "ultra" in lower_plan:
        detected_plan_key = "ultra"
        plan_badge = "Google AI Ultra"
    elif "free" in lower_plan or "basic" in lower_plan or "starter" in lower_plan:
        detected_plan_key = "free"
        plan_badge = "Google AI Free"
    else:
        detected_plan_key = "pro"
        plan_badge = f"Google AI {plan_name}" if "Google" not in plan_name else plan_name

    # Parse Quota Groups
    parsed_groups = {}
    gemini_summary = {
        "weekly_remaining_fraction": 1.0,
        "weekly_reset_time": "",
        "weekly_reset_human": "",
        "weekly_description": "",
        "five_hour_remaining_fraction": 1.0,
        "five_hour_reset_time": "",
        "five_hour_reset_human": "",
        "five_hour_description": ""
    }
    third_party_summary = {
        "weekly_remaining_fraction": 1.0,
        "weekly_reset_time": "",
        "weekly_reset_human": "",
        "weekly_description": "",
        "five_hour_remaining_fraction": 1.0,
        "five_hour_reset_time": "",
        "five_hour_reset_human": "",
        "five_hour_description": ""
    }

    if isinstance(quota_raw, dict) and quota_raw.get("groups"):
        for g in (quota_raw.get("groups") or []):
            d_name = g.get("displayName", "")
            buckets = g.get("buckets") or []
            b_map = {}
            for b in buckets:
                win = b.get("window", "")
                frac = float(b.get("remainingFraction", 1.0))
                reset_t = b.get("resetTime", "")
                desc = b.get("description", "")
                b_map[win] = {
                    "bucketId": b.get("bucketId"),
                    "window": win,
                    "displayName": b.get("displayName"),
                    "remainingFraction": round(frac, 4),
                    "remainingPercent": round(frac * 100.0, 1),
                    "usedPercent": round((1.0 - frac) * 100.0, 1),
                    "resetTime": reset_t,
                    "resetHuman": format_relative_time(reset_t),
                    "description": desc
                }

            if "Gemini" in d_name:
                parsed_groups["gemini"] = {"displayName": d_name, "buckets": b_map}
                if "weekly" in b_map:
                    gemini_summary["weekly_remaining_fraction"] = b_map["weekly"]["remainingFraction"]
                    gemini_summary["weekly_reset_time"] = b_map["weekly"]["resetTime"]
                    gemini_summary["weekly_reset_human"] = b_map["weekly"]["resetHuman"]
                    gemini_summary["weekly_description"] = b_map["weekly"]["description"]
                if "5h" in b_map:
                    gemini_summary["five_hour_remaining_fraction"] = b_map["5h"]["remainingFraction"]
                    gemini_summary["five_hour_reset_time"] = b_map["5h"]["resetTime"]
                    gemini_summary["five_hour_reset_human"] = b_map["5h"]["resetHuman"]
                    gemini_summary["five_hour_description"] = b_map["5h"]["description"]
            else:
                parsed_groups["thirdParty"] = {"displayName": d_name, "buckets": b_map}
                if "weekly" in b_map:
                    third_party_summary["weekly_remaining_fraction"] = b_map["weekly"]["remainingFraction"]
                    third_party_summary["weekly_reset_time"] = b_map["weekly"]["resetTime"]
                    third_party_summary["weekly_reset_human"] = b_map["weekly"]["resetHuman"]
                    third_party_summary["weekly_description"] = b_map["weekly"]["description"]
                if "5h" in b_map:
                    third_party_summary["five_hour_remaining_fraction"] = b_map["5h"]["remainingFraction"]
                    third_party_summary["five_hour_reset_time"] = b_map["5h"]["resetTime"]
                    third_party_summary["five_hour_reset_human"] = b_map["5h"]["resetHuman"]
                    third_party_summary["five_hour_description"] = b_map["5h"]["description"]

    weekly_frac = gemini_summary["weekly_remaining_fraction"]
    five_h_frac = gemini_summary["five_hour_remaining_fraction"]

    res_dict = {
        "success": True,
        "authenticated": True,
        "loggedOut": False,
        "user": {
            "name": user_name,
            "email": user_email,
            "planName": plan_name,
            "planBadge": plan_badge,
            "tierKey": detected_plan_key,
            "availablePromptCredits": (user_status.get("planStatus") or {}).get("availablePromptCredits", 0),
            "availableFlowCredits": (user_status.get("planStatus") or {}).get("availableFlowCredits", 0)
        },
        "gemini": {
            "weeklyPercentRemaining": round(weekly_frac * 100.0, 1),
            "weeklyPercentUsed": round((1.0 - weekly_frac) * 100.0, 1),
            "weeklyResetHuman": gemini_summary["weekly_reset_human"],
            "weeklyResetTime": gemini_summary["weekly_reset_time"],
            "weeklyDescription": gemini_summary["weekly_description"],
            "fiveHourPercentRemaining": round(five_h_frac * 100.0, 1),
            "fiveHourPercentUsed": round((1.0 - five_h_frac) * 100.0, 1),
            "fiveHourResetHuman": gemini_summary["five_hour_reset_human"],
            "fiveHourResetTime": gemini_summary["five_hour_reset_time"],
            "fiveHourDescription": gemini_summary["five_hour_description"]
        },
        "thirdParty": {
            "weeklyPercentRemaining": round(third_party_summary["weekly_remaining_fraction"] * 100.0, 1),
            "weeklyPercentUsed": round((1.0 - third_party_summary["weekly_remaining_fraction"]) * 100.0, 1),
            "weeklyResetHuman": third_party_summary["weekly_reset_human"],
            "weeklyResetTime": third_party_summary["weekly_reset_time"],
            "weeklyDescription": third_party_summary["weekly_description"],
            "fiveHourPercentRemaining": round(third_party_summary["five_hour_remaining_fraction"] * 100.0, 1),
            "fiveHourPercentUsed": round((1.0 - third_party_summary["five_hour_remaining_fraction"]) * 100.0, 1),
            "fiveHourResetHuman": third_party_summary["five_hour_reset_human"],
            "fiveHourResetTime": third_party_summary["five_hour_reset_time"],
            "fiveHourDescription": third_party_summary["five_hour_description"]
        },
        "rawGroups": parsed_groups
    }

    if user_status or quota_raw is not None:
        try:
            db.save_user_profile({
                "name": user_name,
                "email": user_email,
                "planName": plan_name,
                "planBadge": plan_badge,
                "weekly_percent": round(weekly_frac * 100.0, 1),
                "five_hour_percent": round(five_h_frac * 100.0, 1),
                "weekly_reset": gemini_summary["weekly_reset_human"],
                "five_hour_reset": gemini_summary["five_hour_reset_human"],
                "availablePromptCredits": res_dict["user"]["availablePromptCredits"],
                "availableFlowCredits": res_dict["user"]["availableFlowCredits"],
                "tp_weekly_percent": res_dict["thirdParty"]["weeklyPercentRemaining"],
                "tp_five_hour_percent": res_dict["thirdParty"]["fiveHourPercentRemaining"],
                "tp_weekly_reset": res_dict["thirdParty"]["weeklyResetHuman"],
                "tp_five_hour_reset": res_dict["thirdParty"]["fiveHourResetHuman"]
            })
        except Exception:
            pass

    return res_dict

if __name__ == "__main__":
    data = get_quota_summary()
    print(json.dumps(data, indent=2))
