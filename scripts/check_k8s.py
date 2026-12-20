"""Run from the project root with the local frontend forwarded to 18080."""

import json
import subprocess
import time
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

K = ["kubectl", "--context", "docker-desktop", "-n", "scoring-local"]
BODY = Path("tests/data/example_request.json").read_bytes()


def get(*args):
    return subprocess.check_output(K + list(args), text=True)


def counters():
    pods = json.loads(get("get", "pods", "-l", "app=backend", "-o", "json"))
    result = {}
    for pod in pods["items"]:
        if pod["metadata"].get("deletionTimestamp"):
            continue
        name = pod["metadata"]["name"]
        metrics = get(
            "exec",
            name,
            "--",
            "python",
            "-c",
            "from urllib.request import urlopen;print(urlopen('http://127.0.0.1:8000/metrics').read().decode())",
        )
        result[name] = sum(
            int(float(line.split()[-1]))
            for line in metrics.splitlines()
            if line.startswith("scoring_requests_total{") and 'status="ok"' in line
        )
    return result


def predict(i):
    req = Request(
        "http://127.0.0.1:18080/predict",
        data=BODY,
        headers={"Content-Type": "application/json", "X-Experiment-ID": f"probe-{i}"},
    )
    with urlopen(req, timeout=4) as response:
        data = json.load(response)
    if data["revision"] != "k8s-local" or not 0 <= data["default_probability"] <= 1:
        raise ValueError(data)
    return data


if __name__ == "__main__":
    before = counters()
    print("Example:", predict(0))
    print(
        "Variants for 40 additional requests:",
        Counter(predict(i)["variant"] for i in range(1, 41)),
    )
    delta = {key: value - before[key] for key, value in counters().items()}
    print("Requests per replica:", delta)
    if len(delta) != 2 or min(delta.values()) < 1:
        raise RuntimeError("Distribution check failed")
    subprocess.run(K + ["rollout", "restart", "deployment/backend"], check=True)
    proc = subprocess.Popen(
        K + ["rollout", "status", "deployment/backend", "--timeout=90s"]
    )
    ok, errors = 0, []
    while proc.poll() is None:
        try:
            predict(ok)
            ok += 1
        except Exception as exc:
            errors.append(str(exc))
        time.sleep(0.15)
    print("During rollout:", ok, "successful;", len(errors), "failed", errors[:3])
    print("After rollout:", predict(0))
    if proc.returncode or errors or not ok:
        raise SystemExit(1)
