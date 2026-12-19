"""Rule-based dispatch planner. Used when Bedrock fails or returns an invalid plan.

Input shapes match the /dashboard JSON from WarmLink_API:
  shelter: shelterId, name, lat, lng, tempC, status, blanketsNeeded, foodNeeded
  hub:     hubId, name, lat, lng, blanketsAvailable, foodAvailable

Output (same shape the AI is asked to return):
  [{"priority": 1, "shelterId": "S1",
    "pickups": [{"hubId": "H1", "blankets": 20, "food": 30}],
    "reason": "plain English sentence"}]
"""
import math


def _km(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _num(value):
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def rank_plan(shelters, hubs):
    """Coldest shelter first; each draws from the nearest hubs that still have stock."""
    stock = {
        h["hubId"]: {"blankets": _num(h.get("blanketsAvailable")), "food": _num(h.get("foodAvailable"))}
        for h in hubs
    }
    hub_by_id = {h["hubId"]: h for h in hubs}

    needy = [
        s for s in shelters
        if _num(s.get("blanketsNeeded")) > 0 or _num(s.get("foodNeeded")) > 0
    ]
    # Lowest temperature first; for ties, the one asking for more goes first.
    needy.sort(key=lambda s: (
        float(s.get("tempC", 99)),
        -(_num(s.get("blanketsNeeded")) + _num(s.get("foodNeeded"))),
    ))

    plan = []
    for s in needy:
        need_b = _num(s.get("blanketsNeeded"))
        need_f = _num(s.get("foodNeeded"))
        order = sorted(
            hubs,
            key=lambda h: _km(float(s["lat"]), float(s["lng"]), float(h["lat"]), float(h["lng"])),
        )
        pickups = []
        for h in order:
            hid = h["hubId"]
            give_b = min(need_b, stock[hid]["blankets"])
            give_f = min(need_f, stock[hid]["food"])
            if give_b == 0 and give_f == 0:
                continue
            stock[hid]["blankets"] -= give_b
            stock[hid]["food"] -= give_f
            need_b -= give_b
            need_f -= give_f
            pickups.append({"hubId": hid, "blankets": give_b, "food": give_f})
            if need_b == 0 and need_f == 0:
                break

        if not pickups:
            continue
        plan.append({
            "priority": len(plan) + 1,
            "shelterId": s["shelterId"],
            "pickups": pickups,
            "reason": _reason(s, pickups, hub_by_id, need_b, need_f),
        })
    return plan


def _reason(shelter, pickups, hub_by_id, short_b, short_f):
    parts = []
    for p in pickups:
        items = []
        if p["blankets"]:
            items.append(f"{p['blankets']} blankets")
        if p["food"]:
            items.append(f"{p['food']} meals")
        parts.append(f"{' and '.join(items)} from {hub_by_id[p['hubId']]['name']}")
    text = (
        f"Take {'; '.join(parts)} to {shelter['name']}, "
        f"it is {shelter['tempC']}°C there ({shelter.get('status', 'unknown')})."
    )
    if short_b or short_f:
        text += f" Still short by {short_b} blankets and {short_f} meals after this run."
    return text
