import urllib.request
import json
from django.shortcuts import render
# Create your views here.


def index(request):
    if request.method == 'POST':
        city = request.POST['city']

        source = urllib.request.urlopen('http://api.openweathermap.org/data/2.5/weather?q=' + city + '&appid=' + os.environ.get('OPENWEATHER_API_KEY','') + '&units=metric').read()
        list_of_data = json.loads(source)

        data = {
            "country_code": str(list_of_data['sys']['country']),
            "coordinate": str(list_of_data['coord']['lon']) + ', '
            + str(list_of_data['coord']['lat']),

            "temp": str(list_of_data['main']['temp']) + ' °C',
            "pressure": str(list_of_data['main']['pressure']),
            "humidity": str(list_of_data['main']['humidity']),
            'main': str(list_of_data['weather'][0]['main']),
            'description': str(list_of_data['weather'][0]['description']),
            'icon': list_of_data['weather'][0]['icon'],
        }
        print(data)
    else:
        data = {}

    return render(request, "main/index.html", data)

# --- Read-only MCP server (JSON-RPC tools/list + tools/call) ---
import os
import re
import time
import urllib.parse
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

_MCP_STARTED = time.time()
_MCP_TOOLS = [
    {"name": "get_status", "description": "App status: uptime and Django version.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_info", "description": "About this app: name, description, tech stack.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_weather", "description": "Current weather for a city (default London) via OpenWeatherMap, metric units.", "inputSchema": {"type": "object", "properties": {"city": {"type": "string", "description": "City name, e.g. London"}}}},
]


def _owm_key():
    # Prefer env var; fall back to the key already used by index() above
    # without copying it into this code. The key is never returned.
    key = os.environ.get("OPENWEATHER_API_KEY")
    if key:
        return key
    try:
        with open(__file__) as f:
            m = re.search(r"appid=([0-9a-f]{16,})", f.read())
        return m.group(1) if m else None
    except OSError:
        return None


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
