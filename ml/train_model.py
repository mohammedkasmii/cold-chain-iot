"""Train the model used by the application (option A of the ML tutorial, page 10).

    cd server
    uv run python ../ml/train_model.py ../resources/cold_chain.csv

Same method as TP_Cold_Chain.ipynb, but only with inputs the DHT11 project really has: no ambient
temperature, door, compressor or power. Writes the model and its description in server/DHT/ml/.
"""

import hashlib
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error

FEATURES = ["Temperature", "Humidity", "Temp_5min", "Temp_10min", "Temp_15min"]
HORIZON = 15  # minutes; the dataset has one row per minute
OUT = Path(__file__).resolve().parent.parent / "server" / "DHT" / "ml"


def main(path):
    rows = np.genfromtxt(path, delimiter=",", names=True, dtype=None, encoding="utf-8")
    t, h = rows["Temperature"], rows["Humidity"]
    now = np.arange(15, len(t) - HORIZON)
    X = np.column_stack([t[now], h[now], t[now - 5], t[now - 10], t[now - 15]])
    y = t[now + HORIZON]

    n = int(len(X) * 0.8)
    model = RandomForestRegressor(n_estimators=30, max_depth=12, random_state=42, n_jobs=-1)
    model.fit(X[: n - HORIZON], y[: n - HORIZON])
    X_test, y_test = X[n:], y[n:]
    predicted = model.predict(X_test)

    normal = (X_test[:, 0] >= 2) & (X_test[:, 0] <= 8)
    crossing = normal & ((y_test < 2) | (y_test > 8))
    alert = normal & ((predicted < 2) | (predicted > 8))

    model.n_jobs = 1  # one row at a time in Django: threads would only add delay
    OUT.mkdir(exist_ok=True)
    joblib.dump(model, OUT / "model.joblib", compress=3)
    description = {
        "features": FEATURES,
        "horizon_minutes": HORIZON,
        # The model has seen nothing outside these values, so the application refuses to predict there.
        "domain": {
            "temperature": [float(X[: n - HORIZON, [0, 2, 3, 4]].min()), float(X[: n - HORIZON, [0, 2, 3, 4]].max())],
            "humidity": [float(X[: n - HORIZON, 1].min()), float(X[: n - HORIZON, 1].max())],
        },
        "test": {
            "examples": len(X_test),
            "mae": round(float(mean_absolute_error(y_test, predicted)), 4),
            "mae_persistence": round(float(mean_absolute_error(y_test, X_test[:, 0])), 4),
            "crossings": int(crossing.sum()),
            "announced": int((alert & crossing).sum()),
            "false_alarms": int((alert & ~crossing).sum()),
        },
        "sklearn": sklearn.__version__,
        "dataset_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "model_sha256": hashlib.sha256((OUT / "model.joblib").read_bytes()).hexdigest(),
    }
    (OUT / "model.json").write_text(json.dumps(description, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(description, indent=2))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
