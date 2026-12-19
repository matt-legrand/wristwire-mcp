"""WristWire. Local Garmin Connect Personal API tools over MCP stdio."""
import argparse
import getpass
import http.client
import io
import json
import math
import os
import shlex
import stat
import sys
import tempfile
import warnings
import zipfile
from datetime import date, datetime
from pathlib import Path

VERSION = "1.0.0"
HOST = "personal.connectapi.garmin.com"
KEY = Path.home() / ".config/garmin/connect-personal-api-key"
OUTPUT = Path.home() / ".wristwire/fit"
MAX_FIT = 100_000_000
METRICS = ("activities", "sleep", "hrv", "body_battery", "daily", "stress", "heart_rate")


class Problem(Exception):
    """Safe to show to the MCP client."""


def private_dir(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077):
        raise Problem(f"Use a private directory owned by you (mode 700): {directory}")


def configure():
    if not sys.stdin.isatty():
        raise Problem("Run setup from an interactive terminal.")
    private_dir(KEY.parent)
    if KEY.exists() and input("Replace the existing Garmin key? [y/N] ").lower() != "y":
        return
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass("Garmin Personal API key (hidden): ").strip()
    if not valid_key(value):
        raise Problem("Expected a nonempty Personal API key without spaces.")
    with tempfile.NamedTemporaryFile(dir=KEY.parent, delete=False) as tmp:
        tmp.write(value.encode("ascii"))
    os.replace(tmp.name, KEY)
    print("Saved locally. Run the check command to test Garmin access.")


def valid_key(value):
    return 0 < len(value) < 8192 and value.isascii() and value.isprintable() and " " not in value


def request(method, path, auth, binary=False):
    conn = http.client.HTTPSConnection(HOST, timeout=45)
    try:
        conn.request(method, path, headers={"Authorization": auth, "Accept": "*/*"})
        response = conn.getresponse()
        if response.status == 204 and not binary and method == "GET":
            return "[]"
        if response.status != 200:
            raise Problem(f"Garmin HTTP {response.status}. Check access, date or activity ID.")
        limit = 50_000_000 if binary else 8_000_000
        data = response.read(limit + 1)
        if not data or len(data) > limit:
            raise Problem("Empty or oversized Garmin response.")
        return data if binary else data.decode()
    finally:
        conn.close()


def authorize():
    try:
        with os.fdopen(os.open(KEY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            info = os.fstat(f.fileno())
            if (info.st_uid != os.getuid() or info.st_mode & 0o077
                    or not stat.S_ISREG(info.st_mode)):
                raise Problem("The key must be a private file owned by you (mode 600).")
            key = f.read(8192).strip()
    except OSError:
        raise Problem("Cannot open Garmin key. Run setup locally.") from None
    if not valid_key(key):
        raise Problem("Invalid key file. Run setup locally.")
    token = request("POST", "/personalapitoken-service/personal-api/personal-api-key/token",
                    "ApiKey " + key).strip()
    return "Bearer " + token


def paths(day):
    d = date.fromisoformat(day).isoformat()
    query = f"?startDate={d}&endDate={d}"
    return {
        "activities": "/activitylist-service/activities/search/activities" + query + "&start=0&limit=20",
        "sleep": "/sleep-service/sleep/dailySleep?date=" + d,
        "hrv": "/hrv-service/hrv/" + d,
        "body_battery": "/wellness-service/wellness/bodyBattery/reports/daily" + query,
        "daily": "/usersummary-service/v2/dailysummaries" + query,
        "stress": f"/usersummary-service/stats/stress/daily/{d}/{d}",
        "heart_rate": "/wellness-service/wellness/dailyHeartRate?date=" + d,
    }


def fetch(metric, day):
    path = paths(day)[metric]
    return json.loads(request("GET", path, authorize()))


def summarize(data):
    allowed = set("distance duration averageHR maxHR averagePower totalSteps restingHeartRate "
                  "sleepTimeSeconds lastNightAvg weeklyAvg avgStressLevel bodyBatteryHighestValue "
                  "bodyBatteryLowestValue".split())
    rows = data if isinstance(data, list) else [data]
    out = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        facts = {}
        stack = [row]
        while stack:
            for k, v in stack.pop().items():
                if k in allowed and type(v) in (float, int):
                    facts[k] = v
                if isinstance(v, dict):
                    stack.append(v)
        fields = sorted(k for k in row if k.isascii() and k.isidentifier() and len(k) < 64)
        arrays = {k: len(row[k]) for k in fields if isinstance(row[k], list)}
        out.append(dict(fields=fields, arrays=arrays, metrics=facts))
    return dict(count=len(rows), summaries=out)


def activities(start, end, sport="all", over_miles=0):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not 0 <= (last-first).days <= 30:
        raise Problem("Choose 1–31 calendar days.")
    auth = authorize()
    results = {}
    for offset in range(0, 500, 50):
        path = ("/activitylist-service/activities/search/activities"
                f"?startDate={first}&endDate={last}&start={offset}&limit=50")
        if sport != "all":
            path += "&activityType=" + sport
        page = json.loads(request("GET", path, auth))
        if not isinstance(page, list):
            raise Problem("Expected a list of Garmin activities.")
        for row in page:
            stamp = datetime.fromisoformat(row["startTimeLocal"])
            if not first <= stamp.date() <= last:
                raise Problem("Activity outside the requested date range.")
            meters = row.get("distance")
            if over_miles and (meters is None or meters <= over_miles * 1609.344):
                continue
            aid = str(row["activityId"])
            results[aid] = dict(activity_id=aid, local_start=stamp.isoformat(),
                                sport=row["activityType"]["typeKey"], meters=meters,
                                miles=round(meters/1609.344, 4) if meters is not None else None,
                                seconds=row.get("duration"))
        if len(page) < 50:
            return sorted(results.values(), key=lambda x: x["local_start"], reverse=True)
    raise Problem("Too many activities. Try a shorter date range.")


def unpack(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = [f for f in archive.infolist() if f.filename.lower().endswith(".fit")]
            if len(files) != 1 or not 14 <= files[0].file_size <= MAX_FIT:
                raise Problem("Expected one original FIT under 100 MB. Some imports have no FIT.")
            fit = archive.read(files[0])
    except zipfile.BadZipFile:
        raise Problem("Invalid Garmin ZIP or archive checksum.") from None
    if (fit[0] not in (12, 14) or fit[8:12] != b".FIT"
            or len(fit) != fit[0] + int.from_bytes(fit[4:8], "little") + 2):
        raise Problem("Invalid FIT header or length.")
    crc = 0
    for byte in fit:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    if crc:
        raise Problem("FIT checksum failed.")
    return fit


def download(activity_id):
    if not (activity_id.isascii() and activity_id.isdecimal()
            and 1 <= len(activity_id) <= 20 and not activity_id.startswith("0")):
        raise Problem("Use a positive activity ID from garmin_activities.")
    data = request("GET", "/download-service/files/activity/" + activity_id, authorize(), True)
    fit = unpack(data)
    private_dir(OUTPUT.parent)
    private_dir(OUTPUT)
    dest = OUTPUT / f"activity-{activity_id}.fit"
    # Hard-link a completed private file. Never extract a ZIP pathname or replace a file.
    with tempfile.NamedTemporaryFile(dir=OUTPUT) as tmp:
        tmp.write(fit)
        tmp.flush()
        try:
            os.link(tmp.name, dest)
            status = "saved"
        except FileExistsError:
            info = dest.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_size != len(fit)
                    or dest.read_bytes() != fit):
                raise Problem("Destination already exists and is different or unsafe. No overwrite.")
            status = "already saved"
    return dict(status=status, path=str(dest), bytes=len(fit), crc_verified=True)


def tool(name, description, properties, required, writes=False):
    schema = dict(type="object", properties=properties, required=required, additionalProperties=False)
    return dict(name=name, description=description, inputSchema=schema,
                annotations=dict(readOnlyHint=not writes, destructiveHint=False, openWorldHint=True))


DAY = dict(type="string", format="date")
TOOLS = [
    tool("garmin_day", "Read selected metrics, field names and array counts for one day. "
         "Activity summaries are limited to 20.", dict(day=DAY, metric=dict(type="string", enum=list(METRICS))),
         ["day", "metric"]),
    tool("garmin_activities", "List Garmin activities newest first for 1–31 local days inclusive. "
         "Optional over_miles is a strict lower bound when positive. Returns IDs for FIT downloads.",
         dict(start=DAY, end=DAY, sport=dict(type="string", enum=["all", "running", "cycling", "swimming"]),
              over_miles=dict(type="number", minimum=0)), ["start", "end"]),
    tool("garmin_download_fit", "Save one original FIT (may contain GPS and health data) in "
         "~/.wristwire/fit on the server machine. Returns a path and size, never the raw track.",
         dict(activity_id=dict(type="string", pattern="^[1-9][0-9]{0,19}$")), ["activity_id"], True),
]


def dispatch(name, args):
    schema = next(t["inputSchema"] for t in TOOLS if t["name"] == name)
    if type(args) is not dict or not set(schema["required"]) <= args.keys() <= schema["properties"].keys():
        raise Problem("Invalid tool arguments.")
    for k, v in args.items():
        spec = schema["properties"][k]
        if spec["type"] == "number":
            if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                raise Problem("Expected a nonnegative number.")
        elif not isinstance(v, str) or ("enum" in spec and v not in spec["enum"]):
            raise Problem("Invalid option.")
        elif spec.get("format") == "date" and date.fromisoformat(v).isoformat() != v:
            raise Problem("Use YYYY-MM-DD dates.")
    if name == "garmin_day":
        return summarize(fetch(**args))
    if name == "garmin_activities":
        return activities(**args)
    return download(**args)


def handle(method, params):
    if method == "initialize":
        version = params.get("protocolVersion")
        if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            version = "2025-11-25"
        return dict(protocolVersion=version, capabilities={"tools": {}},
                    serverInfo=dict(name="wristwire", version=VERSION))
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method != "tools/call":
        raise LookupError()
    try:
        result = dispatch(params["name"], params.get("arguments", {}))
        return dict(content=[dict(type="text", text=json.dumps(result, allow_nan=False))])
    except Problem as exc:
        message = str(exc)
    except Exception:
        message = "Check the tool name, arguments, Garmin connection and local file permissions."
    return dict(isError=True, content=[dict(type="text", text=message)])


def serve():
    for line in sys.stdin:
        rid = None
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict):
                raise ValueError()
            if "id" not in msg:
                continue
            rid = msg["id"]
            reply = {"result": handle(msg["method"], msg.get("params", {}))}
        except LookupError:
            reply = {"error": dict(code=-32601, message="Unsupported request")}
        except Exception:
            reply = {"error": dict(code=-32600, message="Malformed request")}
        print(json.dumps(dict(jsonrpc="2.0", id=rid, **reply)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="serve", choices=["setup", "check", "serve", "codex", "claude"])
    try:
        command = parser.parse_args().command
        if command in ("codex", "claude"):
            argv = [sys.executable, "-I", str(Path(__file__).resolve())]
            if command == "codex":
                print(shlex.join(["codex", "mcp", "add", "wristwire", "--", *argv]))
            else:
                entry = {"command": argv[0], "args": argv[1:]}
                print(json.dumps({"mcpServers": {"wristwire": entry}}, indent=2))
        elif command == "setup":
            configure()
        elif command == "check":
            authorize()
            print("Garmin accepted your key. No activities downloaded.")
        else:
            serve()
    except Problem as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("WristWire could not complete the request. Check network and file permissions.")
