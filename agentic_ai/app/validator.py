def validate_itinerary(state):

    print("\n========== VALIDATOR ==========")

    itinerary = state["updated_itinerary"]

    environmental_data = state["environmental_data"]

    errors = []

    closed_locations = {
        closure["location"]
        for closure in environmental_data.get("closures", [])
        if closure["status"] == "closed"
    }

    for activity in itinerary["activities"]:

        if activity["location"] in closed_locations:

            errors.append(
                f"{activity['name']} is closed"
            )

    valid = len(errors) == 0

    print("Validation result:", valid)
    print("Errors:", errors)

    return {
        **state,
        "validation_result": {
            "valid": valid,
            "errors": errors
        }
    }