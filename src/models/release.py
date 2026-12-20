"""Train one binary MLP and export its preprocessing and weights."""

import argparse, json, platform, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import onnx
import onnxruntime as ort
from onnx import helper as h, numpy_helper, TensorProto
from onnxruntime.quantization import quantize_dynamic, QuantType
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score, log_loss
from threadpoolctl import threadpool_limits
from src.features.build_features import RAW_COLUMNS
from src.data.make_dataset import TARGET, split


def export(path, scaler, net):
    nodes = []
    tensors = []

    def add(op, a, b, name):
        tensors.append(
            numpy_helper.from_array(np.asarray(b, dtype=np.float32), name + "_param")
        )
        nodes.append(h.make_node(op, [a, name + "_param"], [name]))
        return name

    x = add("Sub", "clients", scaler.mean_, "centered")
    x = add("Div", x, scaler.scale_, "scaled")
    for i, (weights, bias) in enumerate(zip(net.coefs_, net.intercepts_)):
        x = add("MatMul", x, weights, f"w{i}")
        x = add("Add", x, bias, f"b{i}")
        last = i == len(net.coefs_) - 1
        out = "pd" if last else f"hidden{i}"
        nodes.append(h.make_node("Sigmoid" if last else "Relu", [x], [out]))
        x = out

    def info(name, n):
        return h.make_tensor_value_info(name, TensorProto.FLOAT, [None, n])

    graph = h.make_graph(
        nodes, "credit", [info("clients", len(RAW_COLUMNS))], [info("pd", 1)], tensors
    )
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], ir_version=9)
    onnx.checker.check_model(model)
    onnx.save(model, path)


def runtime(path, gpu=False):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    provider = "CUDAExecutionProvider" if gpu else "CPUExecutionProvider"
    session = ort.InferenceSession(str(path), opts, providers=[provider])
    if session.get_providers()[0] != provider:
        raise RuntimeError("Requested provider unavailable")
    return lambda x: session.run(None, {"clients": x})[0].ravel()


def load_test(fn, x, n):
    result = {}
    for batch, workers in [(1, 1), (1, 4), (64, 1), (64, 4)]:

        def call(i):
            start = time.perf_counter_ns()
            fn(x[:batch])
            return (time.perf_counter_ns() - start) / 1e6

        with ThreadPoolExecutor(workers) as pool:
            list(pool.map(call, range(10)))
            start = time.perf_counter()
            times = list(pool.map(call, range(n)))
            elapsed = time.perf_counter() - start
        result[f"batch{batch}_workers{workers}"] = {
            "p95_ms": round(float(np.percentile(times, 95)), 4),
            "rows_s": round(n * batch / elapsed),
        }
    return result


def train(csv, out, n=500, gpu=False):
    df = pd.read_csv(csv)
    if df[RAW_COLUMNS + [TARGET]].isna().any().any() or set(df[TARGET]) != {0, 1}:
        raise ValueError("Invalid training data")
    a, b = split(df)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    raw = a[RAW_COLUMNS].to_numpy(dtype=np.float32)
    scaler = StandardScaler().fit(raw)
    net = MLPClassifier(
        hidden_layer_sizes=(128, 64), early_stopping=True, random_state=42, max_iter=120
    ).fit(scaler.transform(raw), a[TARGET])
    fp = out / "fp32.onnx"
    q = out / "int8.onnx"
    export(fp, scaler, net)
    quantize_dynamic(str(fp), str(q), weight_type=QuantType.QInt8, per_channel=True)
    x = b[RAW_COLUMNS].to_numpy(dtype=np.float32)
    y = b[TARGET]
    predict = lambda t: net.predict_proba(scaler.transform(t))[:, 1]
    ref = predict(x)
    report = {
        "cpu": platform.processor() or platform.machine(),
        "os": platform.system(),
        "train": len(a),
        "test": len(b),
        "calls": n,
        "results": {},
    }
    variants = {
        "sklearn": (predict, None),
        "fp32": (runtime(fp), fp),
        "int8": (runtime(q), q),
    }
    if gpu:
        variants["cuda_fp32"] = (runtime(fp, True), fp)
    for name, (fn, path) in variants.items():
        p = np.array([fn(row[None, :])[0] for row in x]) if name == "int8" else fn(x)
        if name in ("fp32", "cuda_fp32"):
            np.testing.assert_allclose(p, ref, atol=1e-5)
        report["results"][name] = {
            "auc": float(roc_auc_score(y, p)),
            "log_loss": float(log_loss(y, p.astype(float))),
            "max_error": float(np.max(abs(p - ref))),
            "bytes": path.stat().st_size if path else None,
            "load": load_test(fn, x, n),
        }
    (out / "benchmark.json").write_text(json.dumps(report, indent=2))
    if report["results"]["int8"]["auc"] < report["results"]["fp32"]["auc"] - 0.02:
        raise ValueError("INT8 quality regression")
    b.assign(reference_pd=ref).to_csv(out / "reference.csv", index=False)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--out", default="release")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--calls", type=int, default=500)
    args = parser.parse_args()
    with threadpool_limits(1):
        print(json.dumps(train(args.csv, args.out, args.calls, args.gpu), indent=2))
