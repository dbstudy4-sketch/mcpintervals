import os
import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI()

ATHLETE_ID = os.getenv("INTERVALS_ATHLETE_ID", "")
API_KEY = os.getenv("INTERVALS_API_KEY", "")
BASE_URL = "https://intervals.icu/api/v1"

TOOLS = [
    {
        "name": "get_recent_activities",
        "description": "Ambil daftar aktivitas latihan dari Intervals.icu dalam rentang tanggal (YYYY-MM-DD).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "oldest": {"type": "string", "description": "Tanggal awal (YYYY-MM-DD)"},
                "newest": {"type": "string", "description": "Tanggal akhir (YYYY-MM-DD)"},
            },
            "required": ["oldest", "newest"],
        },
    }
]


@app.get("/")
async def health():
    return {"status": "ok", "server": "mcpintervals"}


@app.post("/mcp")
async def mcp_endpoint(request: Request):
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
                "serverInfo": {"name": "mcpintervals", "version": "0.1.0"},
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

        if name == "get_recent_activities":
            url = f"{BASE_URL}/athlete/{ATHLETE_ID}/activities"
            query = {
                "oldest": args.get("oldest"),
                "newest": args.get("newest"),
            }
            async with httpx.AsyncClient() as client:
                resp = await client.get(url, auth=("API_KEY", API_KEY), params=query)
                if resp.status_code != 200:
                    return JSONResponse({
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"Error {resp.status_code}: {resp.text}"}],
                            "isError": True,
                        },
                    })
                return JSONResponse({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": resp.text}],
                    },
                })

    return JSONResponse({
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    })
