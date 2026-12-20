import os, json, sys
from pathlib import Path

os.environ.setdefault("EVIDENTLY_NO_TELEMETRY", "1")
import pandas as pd
import numpy as np
from evidently import Report
from evidently.presets import DataDriftPreset
from sklearn.metrics import roc_auc_score
from src.data.make_dataset import TARGET
from src.features.build_features import RAW_COLUMNS
from src.models.release import runtime


def audit(folder, current, output):
    folder = Path(folder)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    ref = pd.read_csv(folder / "reference.csv")
    cur = pd.read_csv(current)
    report = Report([DataDriftPreset()]).run(
        current_data=cur[RAW_COLUMNS], reference_data=ref[RAW_COLUMNS]
    )
    report.save_html(str(output / "drift.html"))
    details = report.dict()
    (output / "evidently.json").write_text(json.dumps(details, default=str))
    metric = next(
        m for m in details["metrics"] if "DriftedColumnsCount" in m["metric_name"]
    )
    result = {
        "share": float(metric["value"]["share"]),
        "auc_drop": None,
        "conditional_shift": None,
    }
    if TARGET in cur and cur[TARGET].nunique() == 2 and cur[TARGET].notna().all():
        p = runtime(folder / "fp32.onnx")(cur[RAW_COLUMNS].to_numpy(dtype="float32"))
        result["auc_drop"] = float(
            roc_auc_score(ref[TARGET], ref.reference_pd) - roc_auc_score(cur[TARGET], p)
        )

        # Compare observed default rates at similar predicted risk.
        def rates(frame, scores):
            return frame.groupby(
                pd.cut(np.asarray(scores), np.linspace(0, 1, 11), include_lowest=True),
                observed=True,
            )[TARGET].agg(["size", "mean"])

        a = rates(ref, ref.reference_pd)
        b = rates(cur, p)
        valid = a[a["size"] >= 30].index.intersection(b[b["size"] >= 30].index)
        if len(valid):
            result["conditional_shift"] = float(
                np.average(
                    abs(a.loc[valid, "mean"] - b.loc[valid, "mean"]),
                    weights=b.loc[valid, "size"],
                )
            )
    result["retrain"] = (
        result["share"] >= 0.3
        or (result["auc_drop"] or 0) > 0.05
        or (result["conditional_shift"] or 0) > 0.05
    )
    (output / "status.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    print(audit(*sys.argv[1:]))
