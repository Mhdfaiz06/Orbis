from fastapi import FastAPI
from typing import Dict, Any
import json

from .graph import graph


app = FastAPI()


@app.get("/")
def root():
    return {
        "message": "YatraFlow Agentic AI API is running"
    }


@app.post("/environmental-update")
def environmental_update(data: Dict[str, Any]):

    print("\n========== ENVIRONMENTAL UPDATE ==========")
    print(data)

    # Load the current dummy itinerary
    with open("data/itinerary.json", "r") as file:
        itinerary = json.load(file)

    print("\n========== CURRENT ITINERARY ==========")
    print(itinerary)

    # Create the LangGraph state
    initial_state = {
        "trip_id": data["trip_id"],
        "itinerary": itinerary,
        "environmental_data": data["environmental_data"],
        "impact_detected": False,
        "affected_activities": [],
        "constraints": [],
        "updated_itinerary": {},
        "validation_result": {},
        "replanning_required": False
    }

    print("\n========== STARTING LANGGRAPH ==========")

    # Run LangGraph
    result = graph.invoke(initial_state)

    print("\n========== LANGGRAPH RESULT ==========")
    print(result)

    return result