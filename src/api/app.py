import os

import pandas as pd
from fastapi import FastAPI, HTTPException
from src.api.schema import ClientData

from src.models.predict import load_model, predict

MODEL_PATH = os.environ.get("MODEL_PATH", "models/credit_default_model.pkl")

app = FastAPI(title="Credit Default Prediction API")
_bundle = None


def get_bundle():
    global _bundle
    if _bundle is None:
        _bundle = load_model(MODEL_PATH)
    return _bundle


@app.get("/")
def read_root():
    return {"message": "Credit Default Prediction API is alive"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/predict")
def predict_default(data: ClientData):
    try:
        pipeline, threshold = get_bundle()
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="Model file not found")
    df = pd.DataFrame([data.model_dump()])
    pred, proba = predict(pipeline, threshold, df)
    return {
        "default_prediction": int(pred[0]),
        "default_probability": float(proba[0]),
    }
