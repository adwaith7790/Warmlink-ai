"""Run the prompt N times against Bedrock and report pass/fail. Needs boto3 and AWS credentials.

  pip install boto3
  aws configure            (region ap-southeast-2)
  python test_bedrock.py
If the model id is rejected, copy the exact id or inference profile id from the Bedrock console.
"""
import json
import sys
from pathlib import Path

import boto3

from parse_plan import PlanError, _extract_json, validate_plan
from prompt import SYSTEM_PROMPT, build_user_message

REGION = "ap-southeast-2"
MODEL_ID = "global.amazon.nova-2-lite-v1:0"
RUNS = 5

data = json.loads((Path(__file__).parent.parent / "data" / "seed-data.json").read_text())
client = boto3.client("bedrock-runtime", region_name=REGION)

passed = 0
for i in range(1, RUNS + 1):
    resp = client.converse(
        modelId=MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": build_user_message(data["shelters"], data["hubs"])}]}],
        inferenceConfig={"maxTokens": 1500, "temperature": 0.2},
    )
    text = resp["output"]["message"]["content"][0]["text"]
    try:
        plan = validate_plan(_extract_json(text), data["shelters"], data["hubs"])
        passed += 1
        print(f"run {i}: PASS ({len(plan)} shelters, first = {plan[0]['shelterId']})")
    except (PlanError, ValueError) as e:
        print(f"run {i}: FAIL - {e}")
        print(text[:400])

print(f"\n{passed}/{RUNS} passed")
sys.exit(0 if passed == RUNS else 1)
