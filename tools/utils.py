"""Small exact utilities: currency, units, calculator, time in another city. Computed in code, never by the model."""
import ast
import json
import math
import operator
import re
import time
from datetime import datetime
from pathlib import Path

import httpx

#currency (open.er-api.com: no key, updated once a day, attribution required)
RATES_URL = "https://open.er-api.com/v6/latest/{}"
CACHE = Path(__file__).resolve().parent.parent / "rates_cache.json"
CACHE_HOURS = 6
CURRENCY_WORDS = {"dinar": "TND", "dinars": "TND", "tnd": "TND", "euro": "EUR", "euros": "EUR", "dollar": "USD",
                  "dollars": "USD", "usd": "USD", "pound": "GBP", "pounds": "GBP", "sterling": "GBP",
                  "yen": "JPY", "franc": "CHF", "francs": "CHF", "dirham": "AED", "dirhams": "AED",
                  "riyal": "SAR", "riyals": "SAR", "yuan": "CNY", "rupee": "INR", "rupees": "INR",
                  "canadian dollar": "CAD", "canadian dollars": "CAD", "lira": "TRY", "dinar tunisien": "TND"}

def _code(name: str) -> str:
    n = name.strip().lower()
    return CURRENCY_WORDS.get(n) or n.upper()

def _rates(base: str):
    """(rates, fetched_at). Cached on disk for a few hours; an old cache is used if the network is down."""
    cache = {}
    try:
        cache = json.loads(CACHE.read_text())
    except Exception:
        pass
    hit = cache.get(base)
    if hit and time.time() - hit["at"] < CACHE_HOURS * 3600:
        return hit["rates"], hit["at"]
    try:
        r = httpx.get(RATES_URL.format(base), timeout=10)
        r.raise_for_status()
        data = r.json()
        if data.get("result") != "success":
            raise ValueError(data.get("error-type", "bad response"))
        cache[base] = {"rates": data["rates"], "at": time.time()}
        CACHE.write_text(json.dumps(cache))
        return data["rates"], cache[base]["at"]
    except Exception:
        if hit:
            return hit["rates"], hit["at"]
        raise

def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    """Convert money using today's exchange rate. Currencies can be spoken ('euros', 'dinars') or codes
    ('EUR', 'TND'). Use for 'how much is 50 euros in dinars'."""
    a, b = _code(from_currency), _code(to_currency)
    try:
        rates, at = _rates(a)
    except Exception:
        return {"error": "I couldn't get exchange rates right now and have none saved."}
    if b not in rates:
        return {"error": f"I don't have a rate for '{to_currency}'."}
    age_h = (time.time() - at) / 3600
    return {"amount": amount, "from": a, "to": b, "result": round(amount * rates[b], 2),
            "rate": round(rates[b], 4), "rate_age_hours": round(age_h, 1)}

# units 
_LINEAR = {  # unit: (group, factor to the group's base unit)
    **{u: ("length", f) for u, f in {"m": 1, "meter": 1, "meters": 1, "metre": 1, "metres": 1, "km": 1000,
       "kilometer": 1000, "kilometers": 1000, "kilometre": 1000, "kilometres": 1000, "cm": .01,
       "centimeter": .01, "centimeters": .01, "mm": .001, "millimeters": .001, "mile": 1609.344, "miles": 1609.344,
       "foot": .3048, "feet": .3048, "ft": .3048, "inch": .0254, "inches": .0254, "yard": .9144,
       "yards": .9144}.items()},
    **{u: ("mass", f) for u, f in {"kg": 1, "kilogram": 1, "kilograms": 1, "kilo": 1, "kilos": 1, "g": .001,
       "gram": .001, "grams": .001, "lb": .45359237, "lbs": .45359237, "pound": .45359237, "pounds": .45359237,
       "oz": .028349523, "ounce": .028349523, "ounces": .028349523, "ton": 1000, "tons": 1000}.items()},
    **{u: ("volume", f) for u, f in {"l": 1, "liter": 1, "liters": 1, "litre": 1, "litres": 1, "ml": .001,
       "milliliter": .001, "milliliters": .001, "gallon": 3.785411784, "gallons": 3.785411784,
       "cup": .2365882365, "cups": .2365882365, "tablespoon": .0147867648, "tablespoons": .0147867648,
       "tbsp": .0147867648, "teaspoon": .0049289216, "teaspoons": .0049289216, "tsp": .0049289216}.items()},
    **{u: ("speed", f) for u, f in {"m/s": 1, "km/h": 1/3.6, "kph": 1/3.6, "kmh": 1/3.6, "mph": .44704,
       "knots": .514444, "knot": .514444}.items()},
}
_TEMP = {"c": "c", "celsius": "c", "f": "f", "fahrenheit": "f", "k": "k", "kelvin": "k"}

def convert_units(value: float, from_unit: str, to_unit: str) -> dict:
    """Convert between units of length, weight, volume (including cups and spoons), speed and temperature:
    'how many miles is 10 km', '350 Fahrenheit in Celsius', '2 cups in milliliters'."""
    f, t = from_unit.lower().strip(), to_unit.lower().strip()
    if f in _TEMP and t in _TEMP:
        c = {"c": value, "f": (value - 32) * 5 / 9, "k": value - 273.15}[_TEMP[f]]
        out = {"c": c, "f": c * 9 / 5 + 32, "k": c + 273.15}[_TEMP[t]]
        return {"result": round(out, 2), "unit": to_unit}
    if f in _LINEAR and t in _LINEAR:
        if _LINEAR[f][0] != _LINEAR[t][0]:
            return {"error": f"I can't convert {from_unit} to {to_unit}: different kinds of unit."}
        return {"result": round(value * _LINEAR[f][1] / _LINEAR[t][1], 4), "unit": to_unit}
    unknown = [u for u in (f, t) if u not in _LINEAR and u not in _TEMP]
    return {"error": f"I don't know the unit '{unknown[0]}'."}

# calculator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "round": round, "abs": abs, "min": min, "max": max, "log": math.log,
          "log10": math.log10, "sin": math.sin, "cos": math.cos, "tan": math.tan}

def _eval(n):
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        if isinstance(n.op, ast.Pow) and abs(_eval(n.right)) > 100:
            raise ValueError("exponent too large")
        return _OPS[type(n.op)](_eval(n.left), _eval(n.right))
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_eval(n.operand))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
        return _FUNCS[n.func.id](*[_eval(a) for a in n.args])
    if isinstance(n, ast.Name) and n.id in ("pi", "e"):
        return math.pi if n.id == "pi" else math.e
    raise ValueError("unsupported")

def calculate(expression: str) -> dict:
    """Exact arithmetic. Pass a math expression such as '0.18 * 240', '(1200 - 350) / 4', 'sqrt(144)', or
    '18% of 240'. Always use this for any calculation instead of working it out yourself."""
    e = expression.lower().replace("×", "*").replace("÷", "/").replace(",", "").replace("^", "**")
    e = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)", r"(\1/100)*\2", e)
    e = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", e)
    try:
        val = _eval(ast.parse(e.strip(), mode="eval").body)
    except ZeroDivisionError:
        return {"error": "Division by zero."}
    except Exception:
        return {"error": f"I couldn't compute '{expression}'. Ask for a simpler expression."}
    return {"expression": expression, "result": round(val, 6) if isinstance(val, float) else val}

# time in another city 
_ALIASES = {"montreal": "America/Montreal", "new york": "America/New_York", "paris": "Europe/Paris",
            "london": "Europe/London", "tunis": "Africa/Tunis", "tunisia": "Africa/Tunis",
            "berlin": "Europe/Berlin", "dubai": "Asia/Dubai", "tokyo": "Asia/Tokyo", "san francisco": "America/Los_Angeles",
            "los angeles": "America/Los_Angeles", "toronto": "America/Toronto", "vancouver": "America/Vancouver",
            "madrid": "Europe/Madrid", "rome": "Europe/Rome", "brussels": "Europe/Brussels",
            "geneva": "Europe/Zurich", "zurich": "Europe/Zurich", "casablanca": "Africa/Casablanca",
            "cairo": "Africa/Cairo", "riyadh": "Asia/Riyadh", "doha": "Asia/Qatar", "istanbul": "Europe/Istanbul",
            "singapore": "Asia/Singapore", "sydney": "Australia/Sydney", "beijing": "Asia/Shanghai",
            "shanghai": "Asia/Shanghai", "mumbai": "Asia/Kolkata", "delhi": "Asia/Kolkata", "chicago": "America/Chicago",
            "amsterdam": "Europe/Amsterdam", "stockholm": "Europe/Stockholm", "lisbon": "Europe/Lisbon"}

def time_in(place: str) -> dict:
    """The current local time in a city ('Montreal', 'Paris', 'Tokyo'). Use for 'what time is it in X'."""
    from zoneinfo import ZoneInfo, available_timezones
    key = place.lower().strip()
    name = _ALIASES.get(key)
    if not name:
        want = key.replace(" ", "_")
        name = next((z for z in sorted(available_timezones()) if z.lower().endswith("/" + want)), None)
    if not name:
        return {"error": f"I don't know the timezone for '{place}'. Try a big city nearby."}
    now = datetime.now(ZoneInfo(name))
    here = datetime.now().astimezone()
    diff = (now.utcoffset() - here.utcoffset()).total_seconds() / 3600
    return {"place": place, "time": now.strftime("%H:%M"), "day": now.strftime("%A"),
            "hours_from_you": diff if diff != int(diff) else int(diff)}