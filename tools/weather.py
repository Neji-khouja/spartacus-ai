import requests

def get_weather(city: str = "Sousse") -> dict:
    """Get current weather and today's forecast for a city."""
    g = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": city, "count": 1}, timeout=10).json()
    if not g.get("results"):
        return {"error": f"city not found: {city}"}
    p = g["results"][0]
    w = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": p["latitude"], "longitude": p["longitude"],
        "current": "temperature_2m,wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto"}, timeout=10).json()
    return {"city": p["name"], "current": w["current"], "today": {k: v[0] for k, v in w["daily"].items() if k != "time"},
            "source": "Open-Meteo", "link": "https://open-meteo.com"}