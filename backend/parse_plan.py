"""Turn Bedrock's text into a validated plan; fall back to rank_plan if anything is wrong."""
import json
import re

from fallback import rank_plan


class PlanError(ValueError):
    pass


def _extract_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        raise PlanError("no JSON array found")
    return json.loads(text[start:end + 1])


def validate_plan(plan, shelters, hubs):
    """Raise PlanError if the plan is unusable. Returns the plan if it is fine."""
    if not isinstance(plan, list) or not plan:
        raise PlanError("plan is empty or not a list")

    shelter_by_id = {s["shelterId"]: s for s in shelters}
    stock = {
        h["hubId"]: {"blankets": int(h.get("blanketsAvailable", 0)), "food": int(h.get("foodAvailable", 0))}
        for h in hubs
    }
    given = {sid: {"blankets": 0, "food": 0} for sid in shelter_by_id}
    seen = set()

    for item in plan:
        sid = item.get("shelterId")
        if sid not in shelter_by_id:
            raise PlanError(f"unknown shelterId {sid}")
        if sid in seen:
            raise PlanError(f"shelter {sid} listed twice")
        seen.add(sid)
        if not str(item.get("reason", "")).strip():
            raise PlanError(f"missing reason for {sid}")
        pickups = item.get("pickups")
        if not isinstance(pickups, list) or not pickups:
            raise PlanError(f"no pickups for {sid}")
        for p in pickups:
            hid = p.get("hubId")
            if hid not in stock:
                raise PlanError(f"unknown hubId {hid}")
            b, f = p.get("blankets", 0), p.get("food", 0)
            if not isinstance(b, int) or not isinstance(f, int) or b < 0 or f < 0:
                raise PlanError("quantities must be non-negative integers")
            stock[hid]["blankets"] -= b
            stock[hid]["food"] -= f
            given[sid]["blankets"] += b
            given[sid]["food"] += f
            if stock[hid]["blankets"] < 0 or stock[hid]["food"] < 0:
                raise PlanError(f"hub {hid} over-allocated")

    for sid, g in given.items():
        s = shelter_by_id[sid]
        if g["blankets"] > int(s.get("blanketsNeeded", 0)) or g["food"] > int(s.get("foodNeeded", 0)):
            raise PlanError(f"shelter {sid} given more than it needs")
    return plan


def parse_plan(text, shelters, hubs):
    """Returns (plan, source) where source is 'bedrock' or 'fallback'."""
    try:
        plan = validate_plan(_extract_json(text), shelters, hubs)
        for i, item in enumerate(plan, start=1):
            item["priority"] = i
        return plan, "bedrock"
    except (PlanError, ValueError, KeyError, TypeError, AttributeError):
        return rank_plan(shelters, hubs), "fallback"
