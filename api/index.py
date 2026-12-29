import os
import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI()

ATHLETE_ID = os.getenv("INTERVALS_ATHLETE_ID", "")
API_KEY = os.getenv("INTERVALS_API_KEY", "")
MCP_SECRET = os.getenv("MCP_SECRET_TOKEN", "")
BASE_URL = "https://intervals.icu/api/v1"

TOOLS = [
    {
        "name": "get_recent_activities",
        "description": "Ambil ringkasan aktivitas latihan dari Intervals.icu dalam rentang tanggal (YYYY-MM-DD). Otomatis membuang field null dan stub Strava.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "oldest": {"type": "string", "description": "Tanggal awal (YYYY-MM-DD)"},
                "newest": {"type": "string", "description": "Tanggal akhir (YYYY-MM-DD)"},
            },
            "required": ["oldest", "newest"],
        },
    },
    {
        "name": "get_wellness",
        "description": "Ambil data wellness & fitness (CTL, ATL, TSB/form, resting HR, HRV, berat badan, tidur) dari Intervals.icu.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "oldest": {"type": "string", "description": "Tanggal awal (YYYY-MM-DD)"},
                "newest": {"type": "string", "description": "Tanggal akhir (YYYY-MM-DD)"},
            },
            "required": ["oldest", "newest"],
        },
    },
    {
        "name": "get_activity_detail",
        "description": "Ambil detail satu aktivitas berdasarkan ID (misal i228697353), termasuk zona HR, load, dan interval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "activity_id": {"type": "string", "description": "ID aktivitas Intervals.icu"},
            },
            "required": ["activity_id"],
        },
    },
]


def format_pace(speed_ms):
    if not speed_ms or speed_ms <= 0:
        return None
    sec_per_km = 1000 / speed_ms
    mins = int(sec_per_km // 60)
    secs = int(round(sec_per_km % 60))
    if secs == 60:
        mins += 1
        secs = 0
    return f"{mins}:{secs:02d} /km"


def clean_dict(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None}


def summarize_activity(a: dict) -> dict:
    dist_m = a.get("distance") or a.get("icu_distance")
    dur_s = a.get("moving_time") or a.get("icu_recording_time")
    summary = {
        "id": a.get("id"),
        "date": a.get("start_date_local"),
        "type": a.get("type"),
        "name": a.get("name"),
        "source": a.get("source"),
        "distance_km": round(dist_m / 1000, 2) if dist_m else None,
        "duration_min": round(dur_s / 60, 1) if dur_s else None,
        "avg_pace": format_pace(a.get("average_speed")),
        "gap_pace": format_pace(a.get("gap")),
        "avg_hr": a.get("average_heartrate"),
        "max_hr": a.get("max_heartrate"),
        "cadence": round(a.get("average_cadence"), 1) if a.get("average_cadence") else None,
        "elevation_gain_m": round(a.get("total_elevation_gain"), 1) if a.get("total_elevation_gain") else None,
        "load": a.get("icu_training_load"),
        "ctl": round(a.get("icu_ctl"), 1) if a.get("icu_ctl") is not None else None,
        "atl": round(a.get("icu_atl"), 1) if a.get("icu_atl") is not None else None,
        "rpe": a.get("icu_rpe") or a.get("perceived_exertion"),
        "hr_zone_times_sec": a.get("icu_hr_zone_times"),
    }
    return clean_dict(summary)


def summarize_wellness(w: dict) -> dict:
    ctl = w.get("ctl")
    atl = w.get("atl")
    tsb = round(ctl - atl, 1) if ctl is not None and atl is not None else None
    summary = {
        "date": w.get("id"),
        "ctl": round(ctl, 1) if ctl is not None else None,
        "atl": round(atl, 1) if atl is not None else None,
        "tsb": tsb,
        "resting_hr": w.get("restingHR"),
        "hrv": w.get("hrv"),
        "weight_kg": w.get("weight"),
        "sleep_sec": w.get("sleepSecs"),
        "fatigue": w.get("fatigue"),
        "soreness": w.get("soreness"),
        "mood": w.get("mood"),
        "readiness": w.get("readiness"),
    }
    return clean_dict(summary)


def is_authorized(request: Request) -> bool:
    if not MCP_SECRET:
        return True
    auth_header = request.headers.get("Authorization", "")
    return auth_header == f"Bearer {MCP_SECRET}"


@app.get("/")
async def health():
    return {
        "status": "ok",
        "server": "mcpintervals",
        "auth_enabled": bool(MCP_SECRET),
        "tools": [t["name"] for t in TOOLS],
    }


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    if not is_authorized(request):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)

    body = await request.json()
    method = body.get("method")
    req_id = body.get("id")

    if method == "initialize":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mcpintervals", "version": "0.2.0"},
            },
        })

    if method == "notifications/initialized":
        return Response(status_code=204)

    if method == "tools/list":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOLS},
        })

    if method == "tools/call":
        params = body.get("params", {})
        name = params.get("name")
        args = params.get("arguments", {})

        async with httpx.AsyncClient(timeout=15.0) as client:
            if name == "get_recent_activities":
                url = f"{BASE_URL}/athlete/{ATHLETE_ID}/activities"
                resp = await client.get(
                    url,
                    auth=("API_KEY", API_KEY),
                    params={"oldest": args.get("oldest"), "newest": args.get("newest")},
                )
                if resp.status_code != 200:
                    return mcp_error(req_id, f"Error {resp.status_code}: {resp.text}")
                raw = resp.json()
                # Buang stub Strava yang tidak ada datanya
                filtered = [
                    summarize_activity(a)
                    for a in raw
                    if a.get("source") != "STRAVA"
                ]
                return mcp_text(req_id, filtered)

            if name == "get_wellness":
                url = f"{BASE_URL}/athlete/{ATHLETE_ID}/wellness"
                resp = await client.get(
                    url,
                    auth=("API_KEY", API_KEY),
                    params={"oldest": args.get("oldest"), "newest": args.get("newest")},
                )
                if resp.status_code != 200:
                    return mcp_error(req_id, f"Error {resp.status_code}: {resp.text}")
                filtered = [summarize_wellness(w) for w in resp.json()]
                return mcp_text(req_id, filtered)

            if name == "get_activity_detail":
                activity_id = args.get("activity_id")
                url = f"{BASE_URL}/activity/{activity_id}"
                resp = await client.get(url, auth=("API_KEY", API_KEY))
                if resp.status_code != 200:
                    return mcp_error(req_id, f"Error {resp.status_code}: {resp.text}")
                data = resp.json()
                detail = summarize_activity(data)
                detail["lthr"] = data.get("lthr")
                detail["resting_hr"] = data.get("icu_resting_hr")
                detail["hr_zones"] = data.get("icu_hr_zones")
                detail["calories"] = data.get("calories")
                detail["device"] = data.get("device_name")
                detail["description"] = data.get("description")
                return mcp_text(req_id, clean_dict(detail))

    return JSONResponse({
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    })


def mcp_text(req_id, data):
    import json
    return JSONResponse({
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        },
    })


def mcp_error(req_id, message: str):
    return JSONResponse({
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "content": [{"type": "text", "text": message}],
            "isError": True,
        },
    })
