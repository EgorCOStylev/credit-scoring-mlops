"""Forward approved messages from the two Compose services to local Loki."""

import argparse
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
PUSH = "http://127.0.0.1:3100/loki/api/v1/push"


def event(service, line):
    if service == "backend":
        error = re.search(r"inference_failed variant=(fp32|int8)", line)
        if error:
            return error.group()
        if "Application startup complete" in line:
            return "API ready"
    if service == "frontend":
        request = re.search(
            r'"(POST /predict|GET /|GET /sample.json) HTTP/[\d.]+" (\d{3}) ', line
        )
        if request:
            return f"{request[1]} status={request[2]}"
        if "ready for start up" in line:
            return "NGINX ready"


def push(service, values):
    stream = {"stream": {"job": "scoring", "service": service}, "values": values}
    body = json.dumps({"streams": [stream]}).encode()
    req = Request(PUSH, data=body, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as response:
        if response.status != 204:
            raise RuntimeError(response.status)
    print(f"{service}: {len(values)}", flush=True)


def collect(since, until):
    for service in ("backend", "frontend"):
        lines = subprocess.check_output(
            [
                "docker",
                "compose",
                "logs",
                "--no-color",
                "--no-log-prefix",
                "--timestamps",
                "--since",
                str(since),
                "--until",
                str(until),
                service,
            ],
            cwd=ROOT,
            encoding="utf-8",
            errors="replace",
        )
        values = []
        for line in lines.splitlines():
            stamp, _, message = line.partition(" ")
            safe = event(service, message)
            if safe:
                dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                ns = int(dt.timestamp()) * 10**9 + dt.microsecond * 1000
                values.append([str(ns), safe])
        if values:
            push(service, values)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="Send a synthetic error")
    parser.add_argument("--follow", action="store_true", help="Poll every five seconds")
    args = parser.parse_args()
    start = int(time.time()) - 1800
    if args.demo:
        push("demo", [[str(time.time_ns()), "inference_failed synthetic=true"]])
    else:
        try:
            while True:
                end = int(time.time())
                collect(start, end)
                if not args.follow:
                    break
                start = end
                time.sleep(5)
        except KeyboardInterrupt:
            pass
