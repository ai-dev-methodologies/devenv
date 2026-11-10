#!/usr/bin/env python3
"""Read the Codex CLI plan rate limits without an interactive session.

Usage:
    python3 codex_quota.py                      print one table of usage per window.
    python3 codex_quota.py --json               print the response (result) as JSON with accountId, email, token, accessToken and refreshToken masked.
    python3 codex_quota.py --save <path>        save the response to a file with the same keys masked.

Masked keys (any depth, in --json and --save): accountId, email, token, accessToken, refreshToken. Every other
value is kept as the tool sent it, planType and credits.balance included.

Exit codes:
    0  every window has usedPercent < 100 and no limit-reached mark (calls are possible).
    2  any window has usedPercent >= 100, ordinaryUsageAllowed == false, or
       rateLimitReachedType is set (no quota left).
    2  codex missing, not logged in, no response (20 s), parse failure, an unexpected response shape or any
       other error. The reason is one stderr line (fail-closed).

The resetsAt column shows the epoch value and the time in the system's local time zone with its UTC offset
(`2026-01-02 15:33 +0900`).

How it works: start `codex app-server` (stdio JSON-RPC, one JSON per line) as a child process and send
`initialize` -> `initialized` -> `account/rateLimits/read` once.
No model turn (thread/start, turn/start, ...) is sent, so no tokens are used.
No retries. One run is one rate-limit request.

Source of the method names: files produced by `codex app-server generate-ts --out <dir>`
  ClientRequest.ts          method "account/rateLimits/read", params optional (GetAccountRateLimitsParams)
  InitializeParams.ts       clientInfo {name, title, version} required, capabilities may be null
  GetAccountRateLimitsResponse.ts  ordinaryUsageAllowed, rateLimits, rateLimitsByLimitId, accountId
  RateLimitSnapshot.ts      primary / secondary: RateLimitWindow, credits, rateLimitReachedType
  RateLimitWindow.ts        usedPercent, windowDurationMins, resetsAt
supportsLunaReserve in GetAccountRateLimitsParams is not sent, because it records an experiment exposure.
These methods are undocumented; a Codex CLI change can break this script.
"""
import argparse
import json
import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

TIMEOUT_SEC = 20
MASK_KEYS = {"accountId", "email", "token", "accessToken", "refreshToken"}


class QuotaError(Exception):
    """A fail-closed reason. The message is one line."""


def _reader(stream, out_queue):
    for line in stream:
        out_queue.put(line)
    out_queue.put(None)


def _wait_response(out_queue, request_id, deadline):
    """Wait for the response matching request_id. Skip notifications and server requests."""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise QuotaError(f"no response (over {TIMEOUT_SEC} s)")
        try:
            line = out_queue.get(timeout=remaining)
        except queue.Empty:
            raise QuotaError(f"no response (over {TIMEOUT_SEC} s)")
        if line is None:
            raise QuotaError("codex app-server exited without a response")
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            raise QuotaError("failed to parse the response JSON")
        if not isinstance(message, dict) or message.get("id") != request_id:
            continue
        if "method" in message:
            continue  # A request from the server, not a response.
        if "error" in message:
            error = message["error"]
            text = error.get("message") if isinstance(error, dict) else str(error)
            raise QuotaError(f"error response: {text}")
        if "result" not in message:
            raise QuotaError("no result in the response")
        return message["result"]


def _send(process, payload):
    try:
        process.stdin.write(json.dumps(payload) + "\n")
        process.stdin.flush()
    except OSError:
        raise QuotaError("failed to write to codex app-server")


def fetch_rate_limits():
    codex = shutil.which("codex")
    if codex is None:
        raise QuotaError("codex executable not found")
    try:
        process = subprocess.Popen(
            [codex, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
    except OSError as exc:
        raise QuotaError(f"failed to start codex app-server: {exc.strerror}")
    out_queue = queue.Queue()
    threading.Thread(target=_reader, args=(process.stdout, out_queue), daemon=True).start()
    deadline = time.monotonic() + TIMEOUT_SEC
    try:
        _send(process, {
            "method": "initialize",
            "id": 1,
            "params": {
                "clientInfo": {"name": "codex_quota", "title": None, "version": "1.0"},
                "capabilities": None,
            },
        })
        _wait_response(out_queue, 1, deadline)
        _send(process, {"method": "initialized"})
        _send(process, {
            "method": "account/rateLimits/read",
            "id": 2,
            "params": {"excludeResetCreditDetails": True},
        })
        return _wait_response(out_queue, 2, deadline)
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _buckets(result):
    by_id = result.get("rateLimitsByLimitId")
    if isinstance(by_id, dict) and by_id:
        return [(key, snap) for key, snap in by_id.items() if isinstance(snap, dict)]
    snap = result.get("rateLimits")
    if isinstance(snap, dict):
        return [(snap.get("limitId") or "default", snap)]
    raise QuotaError("no rateLimits in the response")


def _local(epoch):
    seconds = epoch / 1000 if epoch > 1e12 else epoch
    return datetime.fromtimestamp(seconds, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %z")


def _window_rows(result):
    rows = []
    for bucket, snap in _buckets(result):
        for slot in ("primary", "secondary"):
            window = snap.get(slot)
            if not isinstance(window, dict):
                continue
            used = window.get("usedPercent")
            if not isinstance(used, (int, float)):
                raise QuotaError("usedPercent has the wrong type")
            resets = window.get("resetsAt")
            if resets is not None and (isinstance(resets, bool) or not isinstance(resets, (int, float))):
                raise QuotaError("resetsAt has the wrong type")
            rows.append({
                "bucket": bucket,
                "slot": slot,
                "used": used,
                "mins": window.get("windowDurationMins"),
                "resets": resets,
                "reached": snap.get("rateLimitReachedType"),
            })
    if not rows:
        raise QuotaError("no rate-limit window in the response")
    return rows


def render_table(rows):
    header = ("bucket", "window", "usedPercent", "windowMins", "resetsAt")
    body = [
        (r["bucket"], r["slot"], f"{r['used']:g}",
         "-" if r["mins"] is None else str(r["mins"]),
         f"{r['resets']} ({_local(r['resets'])})" if r["resets"] is not None else "-")
        for r in rows
    ]
    widths = [max(len(str(line[i])) for line in [header] + body) for i in range(len(header))]
    lines = ["  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(line))
             for line in [header] + body]
    return "\n".join(lines)


def mask(value):
    if isinstance(value, dict):
        return {k: ("***" if k in MASK_KEYS and v is not None else mask(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    return value


def decide(result, rows):
    if result.get("ordinaryUsageAllowed") is False:
        return 2
    if any(r["used"] >= 100 or r["reached"] for r in rows):
        return 2
    return 0


def _run(args):
    result = fetch_rate_limits()
    if not isinstance(result, dict):
        raise QuotaError("result has the wrong type")
    rows = _window_rows(result)
    code = decide(result, rows)
    if args.json:
        out = json.dumps(mask(result), ensure_ascii=False, indent=2)
    else:
        out = render_table(rows) + f"\nexit={code} ({'calls possible' if code == 0 else 'no quota left'})"
    if args.save:
        path = Path(args.save)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump({"exitCode": code, "result": mask(result)}, handle,
                          ensure_ascii=False, indent=2)
                handle.write("\n")
        except OSError as exc:
            raise QuotaError(f"cannot save to {path}: {exc.strerror}")
    print(out)
    return code


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="Read the Codex plan rate limits")
    parser.add_argument("--json", action="store_true", help="print the response as JSON with accountId, email and token keys masked")
    parser.add_argument("--save", metavar="PATH", help="save the response to a file with accountId, email and token keys masked")
    args = parser.parse_args()
    try:
        return _run(args)
    except QuotaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # fail-closed: an unexpected error is exit 2, never a traceback with exit 1
        print(f"ERROR: unexpected {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
