def dummy_replanner(state):

    print("\n========== DUMMY REPLANNER ==========")
    print("Received constraints:", state["constraints"])

    itinerary = state["itinerary"]

    activities = itinerary["activities"].copy()

    removed_ids = {
        constraint["activity_id"]
        for constraint in state["constraints"]
        if constraint["type"] == "remove_activity"
    }

    activities = [
        activity
        for activity in activities
        if activity["id"] not in removed_ids
    ]

    replacement = {
        "id": "A5",
        "name": "Tea Garden Visit",
        "location": "Munnar",
        "start_time": "14:30",
        "end_time": "16:00",
        "duration_minutes": 90,
        "type": "indoor"
    }

    activities.append(replacement)

    updated_itinerary = itinerary.copy()
    updated_itinerary["activities"] = activities

    print("Updated activities:")
    print(activities)

    return {
        **state,
        "updated_itinerary": updated_itinerary
    }