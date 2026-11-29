import requests

def get_weather(city: str = "Sousse") -> dict:
    """Get current weather and the forecast for today, tomorrow and the day after for a city."""
    g = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": city, "count": 1}, timeout=10).json()
    if not g.get("results"):
        return {"error": f"city not found: {city}"}
    p = g["results"][0]
    w = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": p["latitude"], "longitude": p["longitude"],
        "current": "temperature_2m,wind_speed_10m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto", "forecast_days": 3}, timeout=10).json()
    daily = w["daily"]
    days = {name: {"date": daily["time"][i], **{k: v[i] for k, v in daily.items() if k != "time"}}
            for i, name in enumerate(["today", "tomorrow", "day_after_tomorrow"])}
    return {"city": p["name"], "current": w["current"], **days,
            "source": "Open-Meteo", "link": "https://open-meteo.com"}