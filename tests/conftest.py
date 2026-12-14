import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")  # boto3.client() en handler.py lo pide al importar
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory):
    """Genera los datos una vez por sesión con la seed por defecto, igual que en AWS."""
    out = tmp_path_factory.mktemp("data")
    subprocess.run([sys.executable, str(ROOT / "data_generator" / "generate.py"), "--out", str(out)], check=True)
    return out


@pytest.fixture(scope="session")
def read(data_dir):
    def _read(name):
        folder = "scenarios" if name.startswith("S") else "baseline"
        return pd.read_csv(next((data_dir / folder).glob(f"{name}*.csv")), dtype=str, keep_default_na=False)
    return _read


@pytest.fixture(scope="session")
def bundle(data_dir):
    import features as F
    train = pd.concat([F.hourly_features(F.normalize(pd.read_csv(p, dtype=str)))
                       for p in sorted((data_dir / "baseline").glob("*.csv"))])
    return F.train(train)
