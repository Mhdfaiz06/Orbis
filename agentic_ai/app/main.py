"""Run the agent on its own: `uvicorn agentic_ai.app.main:app --port 8000`.

The prototype (origin/lakshmi-new) had a separate FastAPI app with its own sample itinerary. The agent now works on
real Orbis itineraries, so it runs inside the backend: this is the full backend app (planner, editor, monitor and the
agent routes), the same as `uvicorn backend.app.main:app`.
"""

from backend.app.main import app  # noqa: F401
