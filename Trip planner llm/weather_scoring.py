
def calculate_weather_score(weather_condition, indoor, outdoor):
    if not isinstance(weather_condition, str):
        raise ValueError("Weather condition must be a string.")

    if not isinstance(indoor, bool) or not isinstance(outdoor, bool):
        raise ValueError("Indoor and outdoor flags must be Boolean values.")

    weather_condition = weather_condition.strip().lower()

    if weather_condition == "rainy":
        return 1 if indoor else 0

    if weather_condition == "clear":
        return 1 if outdoor else 0

    if weather_condition == "cloudy":
        return 1

    if weather_condition == "hot":
        return 1 if indoor else 0

    return 0
