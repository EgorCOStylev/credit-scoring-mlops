from pathlib import Path
import json
import yaml
import pandas as pd
import pytest


def test_manifests():
    resources = []
    for filename in Path("deploy").rglob("*.yaml"):
        resources.extend(yaml.safe_load_all(filename.read_text(encoding="utf-8")))
    for name in ("compose.yaml", ".github/workflows/ci-cd.yml"):
        yaml.safe_load(Path(name).read_text(encoding="utf-8"))
    services = {
        r["metadata"]["name"]: r for r in resources if r.get("kind") == "Service"
    }
    assert set(services) == {"frontend", "backend"}
    for r in resources:
        if r.get("kind") == "Deployment":
            name = r["metadata"]["name"]
            assert (
                r["spec"]["selector"]["matchLabels"]
                == services[name]["spec"]["selector"]
            )
    assert (
        len(
            json.loads(
                Path("deploy/monitoring/scoring.json").read_text(encoding="utf-8")
            )["panels"]
        )
        == 6
    )


def test_reject_missing_features(tmp_path):
    from src.models.release import train

    data = pd.read_csv("tests/data/sample.csv")
    data.loc[0, "AGE"] = float("nan")
    data.to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(ValueError, match="Invalid training"):
        train(tmp_path / "bad.csv", tmp_path)
