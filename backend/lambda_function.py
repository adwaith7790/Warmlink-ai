import json
import math
import re
import uuid
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

REGION = "ap-southeast-2"
MODEL_ID = "global.amazon.nova-2-lite-v1:0"
dynamodb = boto3.resource("dynamodb", region_name=REGION)
bedrock = boto3.client("bedrock-runtime", region_name=REGION)

shelters_table = dynamodb.Table("WarmLink_Shelters")
hubs_table = dynamodb.Table("WarmLink_Hubs")
tasks_table = dynamodb.Table("WarmLink_Tasks")


class DecimalEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, Decimal):
            return float(o) if o % 1 else int(o)
        return super().default(o)


def response(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(body, cls=DecimalEncoder),
    }


# ---------------------------------------------------------------------------
# Planner (pure functions: no AWS calls, so they can be tested on a laptop)
# ---------------------------------------------------------------------------
class PlanError(ValueError):
    pass


def _num(v):
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return 0


def _km(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def committed_by_task(tasks):
    """Blankets/food already promised by OPEN or CLAIMED tasks, per shelter and per hub."""
    by_shelter, by_hub = {}, {}
    for t in tasks:
        if t.get("status") not in ("OPEN", "CLAIMED"):
            continue
        text = str(t.get("itemsAssigned", ""))
        b = re.search(r"(\d+)\s*blanket", text)
        f = re.search(r"(\d+)\s*(?:food|meal)", text)
        b = int(b.group(1)) if b else 0
        f = int(f.group(1)) if f else 0
        for table, key in ((by_shelter, t.get("shelterId")), (by_hub, t.get("hubId"))):
            cur = table.setdefault(key, [0, 0])
            cur[0] += b
            cur[1] += f
    return by_shelter, by_hub


def remaining_state(shelters, hubs, tasks):
    """Needs and stock left after subtracting tasks that are already open or claimed."""
    by_shelter, by_hub = committed_by_task(tasks)
    s_out = []
    for s in shelters:
        if s.get("status") == "SAFE":
            continue
        c = by_shelter.get(s["shelterId"], [0, 0])
        nb = max(0, _num(s.get("blanketsNeeded")) - c[0])
        nf = max(0, _num(s.get("foodNeeded")) - c[1])
        if nb or nf:
            s_out.append({
                "shelterId": s["shelterId"], "name": s.get("name", ""),
                "status": s.get("status", ""), "tempC": float(s.get("tempC", 99)),
                "lat": float(s["lat"]), "lng": float(s["lng"]),
                "blanketsNeeded": nb, "foodNeeded": nf,
            })
    h_out = []
    for h in hubs:
        c = by_hub.get(h["hubId"], [0, 0])
        h_out.append({
            "hubId": h["hubId"], "name": h.get("name", ""),
            "lat": float(h["lat"]), "lng": float(h["lng"]),
            "blanketsAvailable": max(0, _num(h.get("blanketsAvailable")) - c[0]),
            "foodAvailable": max(0, _num(h.get("foodAvailable")) - c[1]),
        })
    return s_out, h_out


def rank_plan(shelters, hubs):
    """Rule-based planner: coldest first, nearest hub with stock. Returns flat pickup list."""
    stock = {h["hubId"]: [h["blanketsAvailable"], h["foodAvailable"]] for h in hubs}
    names = {h["hubId"]: h["name"] for h in hubs}
    items = []
    for s in sorted(shelters, key=lambda x: (x["tempC"], -(x["blanketsNeeded"] + x["foodNeeded"]))):
        nb, nf = s["blanketsNeeded"], s["foodNeeded"]
        for h in sorted(hubs, key=lambda h: _km(s["lat"], s["lng"], h["lat"], h["lng"])):
            gb, gf = min(nb, stock[h["hubId"]][0]), min(nf, stock[h["hubId"]][1])
            if not gb and not gf:
                continue
            stock[h["hubId"]][0] -= gb
            stock[h["hubId"]][1] -= gf
            nb -= gb
            nf -= gf
            parts = []
            if gb:
                parts.append(f"{gb} blankets")
            if gf:
                parts.append(f"{gf} food packs")
            items.append({
                "hubId": h["hubId"], "shelterId": s["shelterId"], "blankets": gb, "food": gf,
                "reason": (f"Take {' and '.join(parts)} from {names[h['hubId']]} to {s['name']}: "
                           f"{s['status']} shelter at {s['tempC']:g}°C (fallback planner)."),
            })
            if not nb and not nf:
                break
    return items


def extract_json(text):
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        raise PlanError("no JSON array found")
    return json.loads(text[start:end + 1])


def validate_items(items, shelters, hubs):
    """Reject plans that invent IDs or hand out more than exists or is needed."""
    if not isinstance(items, list) or not items:
        raise PlanError("plan is empty or not a list")
    need = {s["shelterId"]: [s["blanketsNeeded"], s["foodNeeded"]] for s in shelters}
    stock = {h["hubId"]: [h["blanketsAvailable"], h["foodAvailable"]] for h in hubs}
    for it in items:
        sid, hid = it.get("shelterId"), it.get("hubId")
        if sid not in need:
            raise PlanError(f"unknown shelterId {sid}")
        if hid not in stock:
            raise PlanError(f"unknown hubId {hid}")
        b, f = it.get("blankets"), it.get("food")
        if not isinstance(b, int) or not isinstance(f, int) or b < 0 or f < 0 or (b == 0 and f == 0):
            raise PlanError("quantities must be whole numbers, at least one above zero")
        if not str(it.get("reason", "")).strip():
            raise PlanError("missing reason")
        need[sid][0] -= b
        need[sid][1] -= f
        stock[hid][0] -= b
        stock[hid][1] -= f
        if min(need[sid]) < 0:
            raise PlanError(f"shelter {sid} given more than it needs")
        if min(stock[hid]) < 0:
            raise PlanError(f"hub {hid} over-allocated")
    return items


def build_prompt(shelters, hubs):
    return f"""You are WarmLink AI, a winter relief supply dispatch coordinator.
Shelters (still in need, coldest matter most): {json.dumps(shelters)}
Donation hubs (stock still available): {json.dumps(hubs)}

Rules:
1. Serve the coldest shelters first (lowest tempC).
2. Never take more from a hub than its blanketsAvailable or foodAvailable, counting everything you already assigned from it.
3. Never give a shelter more than its blanketsNeeded or foodNeeded.
4. Prefer the nearest hub by lat/lng; use two hubs for one shelter only if one cannot cover it.
5. Use only the shelterId and hubId values given. Whole numbers only.
Return ONLY a valid JSON array (no markdown, no extra text), most urgent first. Each object:
{{"hubId": "H1", "shelterId": "S1", "blankets": 20, "food": 30, "reason": "one plain-English sentence"}}"""


def items_to_text(b, f):
    parts = []
    if b:
        parts.append(f"{b} blankets")
    if f:
        parts.append(f"{f} food packs")
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Lambda handler
# ---------------------------------------------------------------------------
def lambda_handler(event, context):
    method = (
        event.get("requestContext", {}).get("http", {}).get("method")
        or event.get("httpMethod")
        or "GET"
    )
    path = event.get("rawPath") or event.get("path") or "/dashboard"

    if method == "OPTIONS":
        return response(200, {"ok": True})

    # 1. GET /dashboard
    if path.endswith("/dashboard") or (method == "GET" and path == "/"):
        return response(
            200,
            {
                "shelters": shelters_table.scan().get("Items", []),
                "hubs": hubs_table.scan().get("Items", []),
                "tasks": tasks_table.scan().get("Items", []),
            },
        )

    # 2. POST /dispatch
    if path.endswith("/dispatch"):
        all_shelters = shelters_table.scan().get("Items", [])
        all_hubs = hubs_table.scan().get("Items", [])
        existing = tasks_table.scan().get("Items", [])

        # Needs and stock left after tasks that are already open or claimed.
        shelters, hubs = remaining_state(all_shelters, all_hubs, existing)
        if not shelters:
            return response(200, {"tasks": [], "source": "none",
                                  "note": "All current needs are already covered by open or claimed tasks."})

        source, bedrock_error = "bedrock", None
        try:
            ai_res = bedrock.converse(
                modelId=MODEL_ID,
                messages=[{"role": "user", "content": [{"text": build_prompt(shelters, hubs)}]}],
                inferenceConfig={"maxTokens": 1200, "temperature": 0.2},
            )
            raw_text = ai_res["output"]["message"]["content"][0]["text"]
            plan = validate_items(extract_json(raw_text), shelters, hubs)
        except Exception as e:  # Bedrock blocked, bad JSON, or an unsafe plan
            bedrock_error = str(e)
            source = "fallback"
            plan = rank_plan(shelters, hubs)

        created_tasks = []
        for i, item in enumerate(plan, start=1):
            task = {
                "taskId": f"T-{uuid.uuid4().hex[:6].upper()}",
                "hubId": item["hubId"],
                "shelterId": item["shelterId"],
                "itemsAssigned": items_to_text(item["blankets"], item["food"]),
                "blankets": item["blankets"],
                "food": item["food"],
                "priority": i,
                "reason": item["reason"],
                "status": "OPEN",
            }
            tasks_table.put_item(Item=task)
            created_tasks.append(task)

        result = {"tasks": created_tasks, "source": source}
        if bedrock_error:
            result["bedrockError"] = bedrock_error
        return response(200, result)

    # 3. POST /claim (unchanged)
    if path.endswith("/claim"):
        body = json.loads(event.get("body") or "{}")
        task_id = body.get("taskId")
        volunteer = body.get("volunteer", "Volunteer")

        try:
            tasks_table.update_item(
                Key={"taskId": task_id},
                UpdateExpression="SET #s = :claimed, claimedBy = :v",
                ConditionExpression="attribute_not_exists(claimedBy) AND #s = :open",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={
                    ":claimed": "CLAIMED",
                    ":open": "OPEN",
                    ":v": volunteer,
                },
            )
            return response(200, {"ok": True, "taskId": task_id, "claimedBy": volunteer})
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return response(409, {"error": "Task already claimed by another volunteer."})
            raise

    return response(404, {"error": f"Unknown route: {method} {path}"})
