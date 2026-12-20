import hashlib, os, logging
from contextlib import asynccontextmanager
from pathlib import Path
import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, Header, HTTPException, Response
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from src.api.schema import ClientData

requests = Counter("scoring_requests", "Predictions", ["variant", "status"])
latency = Histogram(
    "scoring_seconds",
    "Inference time",
    ["variant"],
    buckets=(0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1),
)
share = int(os.getenv("INT8_PERCENT", "0"))
if not 0 <= share <= 100:
    raise ValueError("Invalid INT8_PERCENT")


@asynccontextmanager
async def lifespan(app):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    app.state.sessions = {
        name: ort.InferenceSession(
            str(Path(os.getenv("MODEL_DIR", "release")) / (name + ".onnx")),
            opts,
            providers=["CPUExecutionProvider"],
        )
        for name in ["fp32", "int8"]
    }
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health():
    return {"ready": len(app.state.sessions) == 2}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def route(key, percent):
    bucket = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big") % 100
    return "int8" if key and bucket < percent else "fp32"


@app.post("/predict")
def predict(
    data: ClientData, x_experiment_id: str = Header(default="", max_length=128)
):
    variant = route(x_experiment_id, share)
    try:
        with latency.labels(variant).time():
            x = np.array([list(data.model_dump().values())], dtype=np.float32)
            if not np.isfinite(x).all():
                raise HTTPException(422, "Input out of range")
            p = float(app.state.sessions[variant].run(None, {"clients": x})[0][0, 0])
            if not 0 <= p <= 1:
                raise ValueError("Invalid probability")
    except HTTPException:
        raise
    except Exception:
        requests.labels(variant, "error").inc()
        logging.error("inference_failed variant=%s", variant)
        raise HTTPException(503, "Inference unavailable") from None
    requests.labels(variant, "ok").inc()
    return {
        "default_probability": p,
        "default_prediction": int(p >= 0.5),
        "variant": variant,
        "revision": os.getenv("REVISION", "local"),
    }
