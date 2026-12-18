import json
import uuid
from decimal import Decimal
import boto3
from botocore.exceptions import ClientError

REGION = "ap-southeast-2"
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

    # 2. POST /dispatch (Tries Bedrock AI, falls back automatically if blocked)
    if path.endswith("/dispatch"):
        shelters = shelters_table.scan().get("Items", [])
        hubs = hubs_table.scan().get("Items", [])

        prompt = f"""You are WarmLink AI, a winter relief supply dispatch coordinator.
Given these shelters: {json.dumps(shelters, cls=DecimalEncoder)}
And these donation hubs: {json.dumps(hubs, cls=DecimalEncoder)}

Create a prioritized list of 2 to 4 delivery tasks focusing on CRITICAL and MODERATE shelters.
Return ONLY a valid JSON array (no markdown fences, no extra text). Each object must have:
- "hubId": string
- "shelterId": string
- "itemsAssigned": string (e.g. "25 blankets, 30 food packs")
- "reason": string (one concise sentence explaining priority)"""

        plan = None
        source = "bedrock"
        bedrock_error = None

        try:
            ai_res = bedrock.converse(
                modelId="global.amazon.nova-2-lite-v1:0",
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 800, "temperature": 0.2},
            )
            raw_text = ai_res["output"]["message"]["content"][0]["text"].strip()
            raw_text = raw_text.replace("```json", "").replace("```", "").strip()
            plan = json.loads(raw_text)
        except Exception as e:
            bedrock_error = str(e)
            source = "fallback"
            urgent = sorted(
                [s for s in shelters if s.get("status") != "SAFE"],
                key=lambda s: float(s.get("tempC", 99)),
            )
            plan = []
            for idx, s in enumerate(urgent[:3]):
                hub = hubs[idx % len(hubs)] if hubs else {"hubId": "H1"}
                b_qty = int(s.get("blanketsNeeded", 0))
                f_qty = int(s.get("foodNeeded", 0))
                plan.append({
                    "hubId": hub["hubId"],
                    "shelterId": s["shelterId"],
                    "itemsAssigned": f"{b_qty} blankets, {f_qty} food packs",
                    "reason": f"Priority {s.get('status', 'URGENT')} shelter at {s.get('tempC')}°C (fallback planner).",
                })

        created_tasks = []
        for item in plan:
            task = {
                "taskId": f"T-{uuid.uuid4().hex[:6].upper()}",
                "hubId": item["hubId"],
                "shelterId": item["shelterId"],
                "itemsAssigned": item["itemsAssigned"],
                "reason": item["reason"],
                "status": "OPEN",
            }
            tasks_table.put_item(Item=task)
            created_tasks.append(task)

        result = {"tasks": created_tasks, "source": source}
        if bedrock_error:
            result["bedrockError"] = bedrock_error
        return response(200, result)

    # 3. POST /claim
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
