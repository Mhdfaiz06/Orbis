# ORBiS MCP Server

Model Context Protocol (MCP) stdio server that lets an AI assistant (such as Claude Desktop or an IDE assistant) plan and manage trips through the ORBiS HTTP API.

## Purpose & Safety Rules

- Communicates **only** with the ORBiS HTTP API (`ORBIS_API_URL`) over `httpx` — it never accesses backend internals, databases, or other local files directly.
- **Consent-gated repairs:** The server never accepts a repair automatically.
  - `report_delay` always sends `"commit": False`, creating a proposal for review rather than modifying the itinerary.
  - `decide_proposal` is described for the assistant to call only after the traveller explicitly confirms yes or no.

## Six MCP Tools

1. `parse_trip_request(text: str)`
   - Purpose: Converts a plain-language trip request into structured `preferences`, `missing`, `assumptions`, and `source` (`"rules"` or `"llm"`) without creating an itinerary.
   - Calls `POST /api/nl/parse` with `{"text": text}` (implemented on this `feature/ex-meenakshi-mcp` branch).
2. `plan_trip(preferences: dict)`
   - Purpose: Generates a new trip itinerary and returns a compact `_summary()` (days, dates, and stops without route geometry).
   - Calls `POST /api/plan` with `{"preferences": preferences, "region": region}` (requires `destination`, `start_date`, `number_of_days`, and `budget`, merges safe defaults for omitted fields, and sanitizes `region` such as `"Munnar, Kerala"` -> `"munnar"`).
3. `get_itinerary(itinerary_id: str)`
   - Purpose: Retrieves the current saved itinerary summary (`itinerary_id`, `version`, `days`, and `stops`).
   - Calls `GET /api/itineraries/{itinerary_id}` and returns `_summary(...)`.
4. `list_proposals(itinerary_id: str)`
   - Purpose: Lists pending repair proposals (rain, closure, delay) awaiting traveller approval.
   - Calls `GET /api/proposals?itinerary_id=...&status=pending` and returns `{"proposals": [...]}` containing each proposal's `id`, `source`, `severity`, `reason`, `explanation`, and `base_version`.
5. `decide_proposal(proposal_id: str, base_version: int, accept: bool, note: str = "")`
   - Purpose: Applies or rejects a pending repair proposal only after explicit traveller confirmation.
   - Calls `POST /api/proposals/{proposal_id}/accept` (`{"base_version": base_version}`, returning `_summary(...)`) when `accept=True`, or `POST /api/proposals/{proposal_id}/decline` (`{"note": note}`) when `accept=False`.
6. `report_delay(itinerary_id: str, day: int, minutes: int, from_time: str)`
   - Purpose: Reports that the traveller is running late (`from_time` as `HH:MM`) and returns a pending proposal for review without modifying the itinerary.
   - Calls `POST /api/itineraries/{itinerary_id}/delay` with `{"day": day, "minutes": minutes, "from_time": from_time, "commit": False}`.

## API Contract V2 Backend Endpoints (Implemented on This Branch)

- `POST /api/nl/parse`
  - Accepts `{"text": "..."}` (rejects empty/whitespace text with HTTP `422`; trims and caps text at 600 characters).
  - Returns `preferences`, `missing`, `assumptions`, and `source` (`"rules"` or `"llm"`) using `recommender/nl_preferences.py` without generating an itinerary or inventing destinations/dates. Used by `parse_trip_request`.
- `GET /api/results`
  - Reads `evaluation/results.json` and returns its JSON contents unchanged, or HTTP `404` (`not_found`: `"No evaluation results yet."`) if evaluation results do not exist yet.

## API Error Handling

`_call()` in `mcp_server/server.py` raises `ToolError` (from `mcp.server.mcpserver.exceptions`) rather than `RuntimeError` so MCP clients such as Claude Desktop display actionable messages instead of a generic execution crash:

- **Backend unreachable (`httpx.HTTPError`):** Raises `ToolError` with:
  ```text
  ORBiS API is unreachable at http://localhost:8000. Please check whether the backend is running.
  ```
  (Using the configured `ORBIS_API_URL` base URL.)
- **HTTP error status (`>= 300`):** Raises `ToolError` preserving the HTTP method, path, status code, and response body preview (`Orbis API {method} {path} -> {status_code}: {body}`).
- **Missing core trip fields in `plan_trip`:** Raises `ToolError` listing missing required fields (`destination`, `start_date`, `number_of_days`, `budget`) without calling the backend.

## Environment Variable

- `ORBIS_API_URL` (optional, default: `http://localhost:8000`) — Base URL of the running ORBiS FastAPI backend.

## Installation & Startup (`.venv`)

Dependencies (`mcp>=2,<3` and `httpx>=0.27`, tested with `mcp==2.3.0` and `httpx==0.29.0`) are listed in `requirements.txt`. Install inside the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install "mcp>=2,<3" httpx
```

Start the ORBiS backend in one terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8000
```

Start the MCP server over stdio in a second terminal:

```powershell
.\.venv\Scripts\python.exe -m mcp_server
```

*(Because the server uses standard input/output for JSON-RPC messages, it prints nothing and waits for an MCP client connection.)*

## Claude Desktop MCP Configuration

Add the following entry to `%APPDATA%\Claude\claude_desktop_config.json` (Windows), replacing the paths with your local clone location:

```json
{
  "mcpServers": {
    "orbis": {
      "command": "D:\\Orbis-v1-complete\\.venv\\Scripts\\python.exe",
      "args": ["-m", "mcp_server"],
      "cwd": "D:\\Orbis-v1-complete",
      "env": {
        "ORBIS_API_URL": "http://localhost:8000"
      }
    }
  }
}
```

Restart Claude Desktop after saving so it starts the updated `orbis` stdio server and loads all six tools.

## Running Automated Tests

Run the MCP server and API v2 test suites inside `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/mcp_server/test_tools.py -v
.\.venv\Scripts\python.exe -m pytest tests/backend/test_api_v2.py -v
```

## Verification Results & M5 Acceptance Checklist

### Automated Test Results

- **MCP tests (`tests/mcp_server/test_tools.py`):** `15 passed` (verifies all six registered tools, `_summary()`, `parse_trip_request`, `plan_trip` default-merging/core-field checks/`region` sanitization against `PlanRequest.model_validate()`, `get_itinerary`, `list_proposals` empty & populated `{"proposals": [...]}` responses, `decide_proposal` accept & decline, `report_delay` `commit=False`, and `ToolError` surfacing on HTTP errors and unreachable backend via `MCPServer.call_tool`).
- **API v2 tests (`tests/backend/test_api_v2.py`):** `8 passed` (verifies `POST /api/nl/parse` valid/empty/whitespace/600-char truncation/LLM filtering and `GET /api/results` 200/404 handling).

### Manual Testing Results (Claude Desktop + Live Backend)

- **All six tools tested:** `parse_trip_request`, `plan_trip`, `get_itinerary`, `list_proposals`, `report_delay`, and `decide_proposal` exercised end-to-end against the live FastAPI backend.
- **Backend-unreachable handling tested:** Confirmed stopping the backend returns the clear `ORBiS API is unreachable at http://localhost:8000. Please check whether the backend is running.` error in Claude Desktop without crashing.
- **Proposal acceptance tested successfully:** Accepting a pending proposal updated the itinerary from version `1` to version `2`.
- **Proposal rejection tested successfully:** Declining a subsequent pending proposal left the itinerary unchanged at version `2`.
- **Final itinerary verification passed:** `get_itinerary` confirmed the final stored itinerary state (`version 2`) after acceptance and rejection.

### M5 Acceptance Checklist

- [x] **MCP server starts using stdio:** Verified with `.\.venv\Scripts\python.exe -m mcp_server`.
- [x] **Claude Desktop detects all six tools:** Verified in Claude Desktop and via `mcp.list_tools()`.
- [x] **The tools can parse a trip request, create an itinerary, retrieve it, and list proposals:** Verified end-to-end against the live backend and in unit tests.
- [x] **Proposal acceptance and rejection tested with consent gating:** Acceptance updated the itinerary from version `1` to `2`, rejection kept the itinerary at version `2`, and `report_delay` always sends `commit=False` so itinerary changes happen only after explicit traveller acceptance.
- [x] **Clear error when the backend is unreachable:** Verified in both live Claude Desktop testing with the backend stopped and the `MCPServer.call_tool` regression test.
