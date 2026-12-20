"""Exercise the data-drift trigger without inventing new default labels."""

from pathlib import Path

import pandas as pd

from src.features.build_features import BILL_COLS, PAY_COLS, RAW_COLUMNS
from src.monitoring.watch import audit


def shifted_window(reference):
    # Synthetic stress scenario: older clients, lower limits, higher bills
    # and later payments. Keep the original table and labels untouched.
    window = reference[RAW_COLUMNS].copy()
    window["AGE"] = (window["AGE"] + 10).clip(upper=100)
    window["LIMIT_BAL"] = (window["LIMIT_BAL"] * 0.6).round()
    window[BILL_COLS] = (window[BILL_COLS] * 1.8).round()
    window[PAY_COLS] = (window[PAY_COLS] + 1).clip(upper=8)
    return window


def simulate(folder):
    folder = Path(folder)
    output = folder / "monitoring_shift"
    output.mkdir(exist_ok=True)
    current = output / "current.csv"
    shifted_window(pd.read_csv(folder / "reference.csv")).to_csv(current, index=False)
    return audit(folder, current, output)


if __name__ == "__main__":
    print(simulate("release"))
