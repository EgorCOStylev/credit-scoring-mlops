import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from src.api import serve
from src.models.release import train
from src.features.build_features import RAW_COLUMNS
from threadpoolctl import threadpool_limits


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    path = tmp_path_factory.mktemp("release")
    with threadpool_limits(1):
        result = train("tests/data/sample.csv", path, 10)["results"]
    assert result["fp32"]["max_error"] < 1e-5
    assert result["int8"]["bytes"] < result["fp32"]["bytes"]
    return path


def test_api(release, monkeypatch):
    monkeypatch.setenv("MODEL_DIR", str(release))
    assert list(serve.ClientData.model_fields) == RAW_COLUMNS
    data = json.loads(Path("tests/data/example_request.json").read_text())
    with TestClient(serve.app) as client:
        assert client.get("/health").json()["ready"]
        for percent, name in [(0, "fp32"), (100, "int8")]:
            monkeypatch.setattr(serve, "share", percent)
            r = client.post(
                "/predict", json=data, headers={"X-Experiment-ID": "test"}
            ).json()
            assert r["variant"] == name and 0 <= r["default_probability"] <= 1
        assert client.post("/predict", json={}).status_code == 422
        assert "scoring_requests_total" in client.get("/metrics").text
        assert serve.route("", 100) == "fp32"


def test_shift(release):
    from src.monitoring.demo_shift import simulate

    ref = release / "reference.csv"
    original = ref.read_bytes()
    status = simulate(release)
    assert ref.read_bytes() == original
    # The retraining policy uses 30%, independently of the HTML report threshold.
    assert status["share"] >= 0.3
    assert status["retrain"]
    assert status["auc_drop"] is None and status["conditional_shift"] is None
    assert (release / "monitoring_shift" / "drift.html").is_file()
