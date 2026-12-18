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

## AWS Services Used
- **AWS Lambda (`WarmLink_API`, Python)** — Serverless API (`GET /dashboard`, `POST /dispatch`, `POST /claim`) exposed via a public Function URL.
- **Amazon DynamoDB (`ap-southeast-2`)** — `WarmLink_Hubs` (`H1`, `H2`), `WarmLink_Shelters` (`S1`–`S4`), and `WarmLink_Tasks` with conditional write locks.
- **Amazon Bedrock (`global.amazon.nova-2-lite-v1:0`)** — Generates structured, duplicate-free dispatch plans (with automatic deterministic fallback).

## Known Limitation
On the current AWS account, Amazon Bedrock returns `ValidationException: Operation not allowed` for `global.amazon.nova-2-lite-v1:0` in `ap-southeast-2`. To keep the application reliable, `POST /dispatch` automatically switches to the deterministic priority planner (`"source": "fallback"`) so dispatch tasks are still generated and persisted to DynamoDB without crashing.

## How to Run / Live Links
- **Backend Function URL:** `https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws`
  - `GET /dashboard` — Returns live hubs, shelters, and tasks JSON.
  - `POST /dispatch` — Generates a prioritized dispatch plan and saves `OPEN` tasks to DynamoDB.
  - `POST /claim` — Atomically claims an `OPEN` task (`{ "taskId": "T-XXXXXX", "volunteer": "Name" }`). Returns `200 OK` on the first claim and `409 Conflict` if already claimed.
- **Hosted Frontend URL:** *Pending deployment*
- **Repository Layout:**
  - `backend/lambda_function.py` — Deployed `WarmLink_API` Lambda handler and fallback planner
  - `data/` — Seed data for hubs, shelters, and tasks
  - `frontend/index.html` — Live dashboard web UI
  - `docs/` — Architecture diagram, QA checklist, and demo script
  - `.gitignore` — Excludes local caches and credential files

### Quick Verification (`curl`)
```bash
# 1. Fetch dashboard state
curl [https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws/dashboard](https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws/dashboard)

# 2. Generate prioritized dispatch tasks
curl -X POST [https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws/dispatch](https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws/dispatch)

# 3. Claim a task (run twice to verify 409 Conflict lock)
curl -X POST [https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws/claim](https://rdtmpsi62oa2pnsp7g2pmaloie0baxut.lambda-url.ap-southeast-2.on.aws/claim) \
  -H "Content-Type: application/json" \
  -d '{"taskId":"T-XXXXXX","volunteer":"Sreya"}'


---

### Commit 3: Docs, Demo, Team & AI Tools
*Open edit one last time, scroll to the bottom, press Enter twice, paste this, and commit with message:* **`Add docs links, team roles, and AI tools section`**

```markdown
## Docs
- [QA & Test Checklist](docs/test-checklist.md)
- [Demo Script](docs/demo-script.md)

## Demo Video
*Pending — YouTube link (Public or Unlisted, under 3 minutes) will be added before December 20, 2026.*

## Team
- **Sreya** — Cloud Infrastructure & Core Backend (`AWS Lambda`, `DynamoDB`, Function URL)
- **Gayatri** — AI Prompt Engineering, Seed Data & Fallback Logic (`Bedrock Nova 2 Lite`)
- **Adwaith** — Frontend & Live Dashboard UI
- **Parthiv** — Repo Setup, QA Testing, Docs & Pitch Demo

## AI Tools Used
- **Amazon Bedrock (`global.amazon.nova-2-lite-v1:0`)** inside the application for dispatch plan generation.
- **Google Gemini** for architecture planning, documentation drafting, and debugging assistance.
