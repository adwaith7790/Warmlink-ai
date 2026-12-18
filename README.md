# Warmlink-ai


Winter relief coordination built on AWS Lambda, DynamoDB, and Amazon Bedrock — prioritizing urgent shelter needs and preventing double-dispatched volunteer pickups.

## Problem
On severe winter nights, shelters face sudden blanket shortages while volunteers stand by with supplies. Manual coordination via calls and spreadsheets causes missed urgent needs and double-dispatches where two volunteers head to the same stop.

## Solution
WarmLink AI unites live shelter data, dispatch planning, and atomic volunteer claiming in one web dashboard:
- **Live dashboard** tracking hubs, shelters, and task statuses (`CRITICAL`, `MODERATE`, `SAFE`, `OPEN`, `CLAIMED`).
- **AI dispatch planning** via Amazon Bedrock (`global.amazon.nova-2-lite-v1:0`) with an automatic deterministic fallback planner (ranking by lowest temperature first) if the model is unavailable or returns an error.
- **Double-claim protection** using DynamoDB conditional write locks so a second claim on the same task returns `409 Conflict`.

## Architecture
![WarmLink AI Architecture](docs/architecture.png)

**Flow:** Frontend Web UI (`frontend/index.html`) → AWS Lambda Function URL (`ap-southeast-2`, CORS enabled) → Amazon DynamoDB (`WarmLink_Hubs`, `WarmLink_Shelters`, `WarmLink_Tasks`) + Amazon Bedrock (`global.amazon.nova-2-lite-v1:0`).

