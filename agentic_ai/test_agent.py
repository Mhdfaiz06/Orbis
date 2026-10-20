import json

from app.graph import graph


with open("data/itinerary.json", "r") as file:
    itinerary = json.load(file)


environmental_data = {
    "closures": [
        {
            "location": "Eravikulam National Park",
            "status": "closed"
        }
    ]
}


initial_state = {
    "trip_id": "TRIP001",
    "itinerary": itinerary,
    "environmental_data": environmental_data,
    "impact_detected": False,
    "affected_activities": [],
    "constraints": [],
    "updated_itinerary": {},
    "validation_result": {},
    "replanning_required": False
}


result = graph.invoke(initial_state)


print("\nFINAL RESULT")
print(result)