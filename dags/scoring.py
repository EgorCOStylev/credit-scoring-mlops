"""Daily scoring checks and model candidates, with isolated ML dependencies."""

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from airflow.decorators import dag, task
from airflow.models.param import Param
from airflow.operators.python import get_current_context

ROOT = Path(os.getenv("SCORING_HOME", "/opt/scoring"))
PYTHON = os.getenv("SCORING_PYTHON", sys.executable)


def signature():
    return hashlib.sha256((ROOT / "train.csv").read_bytes()).hexdigest()


@dag(
    schedule="@daily",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    tags=["scoring"],
    params={
        "window": Param("current", enum=["current", "stable", "shift"], type="string")
    },
)
def scoring():
    @task(retries=1)
    def inspect_window():
        ctx = get_current_context()
        window = ctx["params"]["window"]
        source = {
            "current": ROOT / "current.csv",
            "stable": ROOT / "release" / "reference.csv",
            "shift": ROOT / "shift.csv",
        }[window]
        report = ROOT / "monitoring" / ctx["ts_nodash"]
        subprocess.run(
            [PYTHON, "-m", "src.monitoring.watch", ROOT / "release", source, report],
            check=True,
        )
        status = json.loads((report / "status.json").read_text())
        marker = ROOT / "last_training"
        digest = signature()
        reasons = []
        if not marker.exists() or marker.read_text() != digest:
            reasons.append("new_data")
        if status["retrain"]:
            reasons.append("drift")
        if ctx["logical_date"].weekday() == 0:
            reasons.append("weekly")
        return {"reasons": reasons, "signature": digest, "window": window, **status}

    @task
    def candidate(decision):
        from airflow.exceptions import AirflowSkipException

        if not decision["reasons"]:
            raise AirflowSkipException("Stable window and unchanged training data")
        if signature() != decision["signature"]:
            raise ValueError("Training data changed during inspection")
        out = ROOT / "candidates" / get_current_context()["ts_nodash"]
        subprocess.run(
            [PYTHON, "-m", "src.models.release", ROOT / "train.csv", "--out", out],
            check=True,
        )
        results = json.loads((out / "benchmark.json").read_text())["results"]
        auc = results["fp32"]["auc"]
        if not 0.70 <= auc <= 1:
            raise ValueError("Invalid candidate quality")
        (out / "decision.json").write_text(json.dumps(decision, indent=2))
        (ROOT / "last_training").write_text(decision["signature"])
        return {"folder": str(out), "auc": auc}

    candidate(inspect_window())


scoring_dag = scoring()
