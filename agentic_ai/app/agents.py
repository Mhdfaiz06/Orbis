def impact_analyzer(state):

    print("\n========== IMPACT ANALYZER ==========")

    itinerary = state["itinerary"]
    environmental_data = state["environmental_data"]

    affected_activities = []

    closures = environmental_data.get("closures", [])

    print("Closures:", closures)

    for activity in itinerary["activities"]:

        print(
            "Checking:",
            activity["id"],
            activity["location"]
        )

        for closure in closures:

            print(
                "Against closure:",
                closure["location"],
                closure["status"]
            )

            if (
                activity["location"] == closure["location"]
                and closure["status"] == "closed"
            ):
                affected_activities.append(activity["id"])

    impact_detected = len(affected_activities) > 0

    print("Affected activities:", affected_activities)
    print("Impact detected:", impact_detected)

    return {
        **state,
        "impact_detected": impact_detected,
        "affected_activities": affected_activities,
        "replanning_required": impact_detected
    }
def constraint_generator(state):

    print("\n========== CONSTRAINT GENERATOR ==========")

    constraints = []

    for activity_id in state["affected_activities"]:

        constraint = {
            "type": "remove_activity",
            "activity_id": activity_id,
            "reason": "Location is closed"
        }

        constraints.append(constraint)

    print("Generated constraints:", constraints)

    return {
        **state,
        "constraints": constraints
    }