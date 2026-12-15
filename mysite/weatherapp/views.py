import json
import os
import urllib.error
import urllib.parse
import urllib.request

from django.shortcuts import render

# Create your views here.


def index(request):
    data = {}
    if request.method == 'POST':
        city = (request.POST.get('city') or '').strip()
        api_key = os.environ.get('OPENWEATHER_API_KEY', '')
        if not city:
            data = {"error": "Please enter a city name."}
        elif not api_key:
            data = {"error": "Weather service is not configured."}
        else:
            url = (
                'https://api.openweathermap.org/data/2.5/weather?q='
                + urllib.parse.quote(city)
                + '&appid=' + urllib.parse.quote(api_key)
                + '&units=metric'
            )
            try:
                with urllib.request.urlopen(url, timeout=10) as response:
                    list_of_data = json.loads(response.read())
                weather = (list_of_data.get('weather') or [{}])[0]
                main = list_of_data.get('main') or {}
                coord = list_of_data.get('coord') or {}
                data = {
                    "country_code": str((list_of_data.get('sys') or {}).get('country', '')),
                    "coordinate": str(coord.get('lon', '')) + ', ' + str(coord.get('lat', '')),
                    "temp": str(main.get('temp', '')) + ' \u00b0C',
                    "pressure": str(main.get('pressure', '')),
                    "humidity": str(main.get('humidity', '')),
                    'main': str(weather.get('main', '')),
                    'description': str(weather.get('description', '')),
                    'icon': weather.get('icon', ''),
                }
                if not data["country_code"] or main.get('temp') is None:
                    data = {"error": "Could not find weather for that city."}
            except urllib.error.HTTPError as exc:
                # 404 = unknown city, 401 = bad key, etc. Never 500 on upstream.
                data = {"error": "City not found. Please check the name and try again."
                        if exc.code == 404 else
                        "Weather service is unavailable right now. Please try again later."}
            except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                data = {"error": "Weather service is unavailable right now. Please try again later."}

    return render(request, "main/index.html", data)


# --- Read-only MCP server (JSON-RPC tools/list + tools/call) ---
import time
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

_MCP_STARTED = time.time()
_MCP_TOOLS = [
    {"name": "get_status", "description": "App status: uptime and Django version.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_info", "description": "About this app: name, description, tech stack.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_weather", "description": "Current weather for a city (default London) via OpenWeatherMap, metric units.", "inputSchema": {"type": "object", "properties": {"city": {"type": "string", "description": "City name, e.g. London"}}}},
    {"name": "get_forecast", "description": "5-day forecast for a city (default London) via OpenWeatherMap, summarized per day, metric units.", "inputSchema": {"type": "object", "properties": {"city": {"type": "string", "description": "City name, e.g. London"}}}},
    {"name": "convert_temp", "description": "Convert a temperature between C, F and K.", "inputSchema": {"type": "object", "properties": {"value": {"type": "number", "description": "Temperature value"}, "from": {"type": "string", "enum": ["C", "F", "K"], "description": "Source unit"}, "to": {"type": "string", "enum": ["C", "F", "K"], "description": "Target unit"}}, "required": ["value", "from", "to"]}},
    {"name": "calculate_dew_point", "description": "Dew point (C) from temperature C and relative humidity % (Magnus formula). Pure calculation, no API key.", "inputSchema": {"type": "object", "properties": {"tempC": {"type": "number"}, "humidity": {"type": "number", "description": "Relative humidity 1-100"}}, "required": ["tempC", "humidity"]}},
    {"name": "convert_wind_speed", "description": "Convert wind speed between ms, kmh, mph and knots. Pure calculation, no API key.", "inputSchema": {"type": "object", "properties": {"value": {"type": "number"}, "from": {"type": "string", "enum": ["ms", "kmh", "mph", "knots"]}, "to": {"type": "string", "enum": ["ms", "kmh", "mph", "knots"]}}, "required": ["value", "from", "to"]}},
]


class _McpError(Exception):
    """JSON-RPC error with a safe, caller-facing message."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _owm_key():
    # Env only; the key is never returned to callers.
    return os.environ.get("OPENWEATHER_API_KEY") or None


def _mcp_call(name, args):
    import django
    if name == "get_status":
        return {"app": "Weather-App", "ok": True,
                "uptimeSeconds": int(time.time() - _MCP_STARTED),
                "djangoVersion": django.get_version()}
    if name == "get_info":
        return {"app": "Weather App (Django)",
                "description": "City weather lookup using the OpenWeatherMap API.",
                "stack": ["Django", "Python", "OpenWeatherMap API"]}
    if name == "get_weather":
        city = (args or {}).get("city") or "London"
        key = _owm_key()
        if not key:
            raise RuntimeError("Weather API key not configured")
        url = ("https://api.openweathermap.org/data/2.5/weather?q="
               + urllib.parse.quote(str(city)) + "&appid=" + key + "&units=metric")
        with urllib.request.urlopen(url, timeout=15) as resp:
            d = json.loads(resp.read())
        return {"city": d.get("name"), "country": d["sys"]["country"],
                "tempC": d["main"]["temp"], "feelsLikeC": d["main"]["feels_like"],
                "humidity": d["main"]["humidity"], "pressure": d["main"]["pressure"],
                "condition": d["weather"][0]["main"],
                "description": d["weather"][0]["description"],
                "windMs": d.get("wind", {}).get("speed")}
    if name == "get_forecast":
        city = (args or {}).get("city") or "London"
        key = _owm_key()
        if not key:
            raise RuntimeError("Weather API key not configured")
        url = ("https://api.openweathermap.org/data/2.5/forecast?q="
               + urllib.parse.quote(str(city)) + "&appid=" + key + "&units=metric")
        with urllib.request.urlopen(url, timeout=15) as resp:
            d = json.loads(resp.read())
        # Summarize the 3-hourly entries (up to 40) into one row per day.
        days = {}
        for entry in d.get("list", []):
            date = str(entry.get("dt_txt", ""))[:10]
            if not date:
                continue
            main = entry.get("main", {})
            weather = (entry.get("weather") or [{}])[0]
            day = days.setdefault(date, {"date": date, "tempMinC": None, "tempMaxC": None,
                                         "humidities": [], "conditions": [],
                                         "maxWindMs": None, "maxPrecipProbability": None})
            for field, key_name in (("tempMinC", "temp_min"), ("tempMaxC", "temp_max")):
                val = main.get(key_name, main.get("temp"))
                if val is not None:
                    cur = day[field]
                    day[field] = val if cur is None else (min(cur, val) if field == "tempMinC" else max(cur, val))
            if main.get("humidity") is not None:
                day["humidities"].append(main["humidity"])
            if weather.get("main") and weather["main"] not in day["conditions"]:
                day["conditions"].append(weather["main"])
            wind = entry.get("wind", {}).get("speed")
            if wind is not None:
                day["maxWindMs"] = wind if day["maxWindMs"] is None else max(day["maxWindMs"], wind)
            pop = entry.get("pop")
            if pop is not None:
                day["maxPrecipProbability"] = pop if day["maxPrecipProbability"] is None else max(day["maxPrecipProbability"], pop)
        forecast = []
        for date in sorted(days):
            day = days[date]
            humidities = day.pop("humidities")
            day["avgHumidity"] = round(sum(humidities) / len(humidities)) if humidities else None
            forecast.append(day)
        city_info = d.get("city", {})
        return {"city": city_info.get("name"), "country": city_info.get("country"),
                "units": "metric", "source": "OpenWeatherMap 5-day / 3-hour forecast, summarized per day",
                "forecast": forecast}
    if name == "convert_temp":
        args = args or {}
        aliases = {"C": "C", "CELSIUS": "C", "F": "F", "FAHRENHEIT": "F", "K": "K", "KELVIN": "K"}
        src = aliases.get(str(args.get("from", "")).strip().upper())
        dst = aliases.get(str(args.get("to", "")).strip().upper())
        try:
            value = float(args.get("value"))
        except (TypeError, ValueError):
            raise _McpError(-32602, "value must be a number")
        if src is None or dst is None:
            raise _McpError(-32602, "from and to must each be one of C, F, K")
        celsius = {"C": value, "F": (value - 32) * 5 / 9, "K": value - 273.15}[src]
        if celsius < -273.15:
            raise _McpError(-32602, "temperature below absolute zero")
        result = {"C": celsius, "F": celsius * 9 / 5 + 32, "K": celsius + 273.15}[dst]
        return {"value": value, "from": src, "to": dst, "result": round(result, 2), "unit": dst}
    if name == "calculate_dew_point":
        import math
        args = args or {}
        try:
            temp_c = float(args.get("tempC"))
            humidity = float(args.get("humidity"))
        except (TypeError, ValueError):
            raise _McpError(-32602, "tempC and humidity must be numbers")
        if not (-80 <= temp_c <= 60):
            raise _McpError(-32602, "tempC must be between -80 and 60")
        if not (0 < humidity <= 100):
            raise _McpError(-32602, "humidity must be > 0 and <= 100")
        # Magnus formula (a=17.27, b=237.7 C).
        alpha = (17.27 * temp_c / (237.7 + temp_c)) + math.log(humidity / 100.0)
        dew = 237.7 * alpha / (17.27 - alpha)
        return {"tempC": temp_c, "humidity": humidity,
                "dewPointC": round(dew, 2), "formula": "Magnus (a=17.27, b=237.7)"}
    if name == "convert_wind_speed":
        args = args or {}
        # Factor to metres per second.
        factors = {"ms": 1.0, "kmh": 1 / 3.6, "mph": 0.44704, "knots": 0.514444}
        src = str(args.get("from", "")).strip().lower()
        dst = str(args.get("to", "")).strip().lower()
        try:
            value = float(args.get("value"))
        except (TypeError, ValueError):
            raise _McpError(-32602, "value must be a number")
        if src not in factors or dst not in factors:
            raise _McpError(-32602, "from and to must each be one of ms, kmh, mph, knots")
        if value < 0:
            raise _McpError(-32602, "value must be >= 0")
        result = value * factors[src] / factors[dst]
        return {"value": value, "from": src, "to": dst, "result": round(result, 2)}
    return None


@csrf_exempt
def mcp(request):
    if request.method != "POST":
        return JsonResponse({"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32600, "message": "POST only"}}, status=405)
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32700, "message": "Parse error"}})
    rid = body.get("id", 1)
    method = body.get("method")
    if method == "tools/list":
        return JsonResponse({"jsonrpc": "2.0", "id": rid, "result": {"tools": _MCP_TOOLS}})
    if method == "tools/call":
        params = body.get("params") or {}
        try:
            data = _mcp_call(params.get("name"), params.get("arguments"))
        except _McpError as e:
            return JsonResponse({"jsonrpc": "2.0", "id": rid,
                                 "error": {"code": e.code, "message": e.message}})
        except Exception:
            return JsonResponse({"jsonrpc": "2.0", "id": rid,
                                 "error": {"code": -32000, "message": "Tool failed"}})
        if data is None:
            return JsonResponse({"jsonrpc": "2.0", "id": rid,
                                 "error": {"code": -32601, "message": "Unknown tool: %s" % params.get("name")}})
        return JsonResponse({"jsonrpc": "2.0", "id": rid, "result": {
            "content": [{"type": "text", "text": json.dumps(data, indent=2)}]}})
    return JsonResponse({"jsonrpc": "2.0", "id": rid,
                         "error": {"code": -32601, "message": "Method not found: %s" % method}})
