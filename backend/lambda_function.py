import json
from decimal import Decimal
import boto3

REGION = "ap-southeast-2"
dynamodb = boto3.resource("dynamodb", region_name=REGION)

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

    return response(404, {"error": f"Unknown route: {method} {path}"})

