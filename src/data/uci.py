"""Reproduce the UCI table without changing the original DVC pointer."""

import hashlib
import yaml
import io
import sys
import zipfile
from pathlib import Path
from urllib.request import urlopen
import pandas as pd
from src.data.make_dataset import TARGET
from src.features.build_features import RAW_COLUMNS

URL = "https://archive.ics.uci.edu/static/public/350/default+of+credit+card+clients.zip"


def prepare(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        table = pd.read_excel(
            io.BytesIO(
                archive.read(next(n for n in archive.namelist() if n.endswith(".xls")))
            ),
            header=1,
        )
    assert table.shape == (30000, 25) and list(table.columns[1:-1]) == RAW_COLUMNS
    table.columns = ["ID", *RAW_COLUMNS, TARGET]
    assert table[TARGET].sum() == 6636 and table.ID.is_unique
    path = Path("data/raw/uci.csv")
    pointer = yaml.safe_load(path.with_suffix(".csv.dvc").read_text())["outs"][0]
    data = table.to_csv(index=False, lineterminator="\n").encode()
    if hashlib.md5(data, usedforsecurity=False).hexdigest() != pointer["md5"]:
        raise ValueError("UCI table differs from the pinned DVC version")
    path.write_bytes(data)


if __name__ == "__main__":
    prepare(
        Path(sys.argv[1]).read_bytes()
        if len(sys.argv) > 1
        else urlopen(URL, timeout=90).read()
    )
