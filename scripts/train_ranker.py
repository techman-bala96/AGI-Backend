"""
Train an XGBoost ranking model for slot-image matching (LambdaMART-style).
- Default: synthetic data (features -> hybrid-like target).
- With --triplets CSV: train from human labels (group_id, feat_1..feat_14, label).
  CSV format: header group_id,f1,f2,...,f14,label; one row per (slot, candidate); label = relevance (higher = better).
  Groups are slot IDs; XGBoost rank:pairwise uses groups for listwise ranking.
Run from backend: python -m scripts.train_ranker [--out model.json] [--triplets path/to/triplets.csv]
"""
import argparse
import numpy as np
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def train_from_triplets_csv(csv_path: str, out_path: str) -> bool:
    """Train XGBoost rank:pairwise from CSV with columns group_id, f1..f14, label."""
    try:
        import xgboost as xgb
        import pandas as pd
    except ImportError:
        print("Install xgboost and pandas")
        return False
    df = pd.read_csv(csv_path)
    if "group_id" not in df.columns or "label" not in df.columns:
        print("CSV must have group_id and label columns plus f1..f14 (or 14 feature columns)")
        return False
    grp = df["group_id"].values
    y = df["label"].values.astype(np.float32)
    feat_cols = [c for c in df.columns if c not in ("group_id", "label")]
    if len(feat_cols) < 14:
        feat_cols = [f"f{i}" for i in range(1, 15) if f"f{i}" in df.columns]
    if len(feat_cols) < 14:
        print("Need 14 feature columns (f1..f14 or similar)")
        return False
    X = df[feat_cols].values.astype(np.float32)
    dtrain = xgb.DMatrix(X, label=y)
    _, counts = np.unique(grp, return_counts=True)
    dtrain.set_group(list(counts.astype(int)))
    params = {
        "objective": "rank:pairwise",
        "max_depth": 4,
        "eta": 0.1,
        "nthread": 4,
    }
    model = xgb.train(params, dtrain, num_boost_round=50)
    model.save_model(out_path)
    print(f"Saved LambdaMART-style model to {out_path}")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="ranking_model.json", help="Output model path")
    parser.add_argument("--samples", type=int, default=2000, help="Number of synthetic samples (when not using --triplets)")
    parser.add_argument("--triplets", default="", help="CSV path: group_id, f1..f14, label for rank:pairwise training")
    args = parser.parse_args()

    try:
        import xgboost as xgb
    except ImportError:
        print("Install xgboost: pip install xgboost")
        return 1

    out_path = args.out
    if not os.path.isabs(out_path):
        out_path = os.path.join(os.path.dirname(__file__), "..", out_path)

    if args.triplets and os.path.isfile(args.triplets):
        if train_from_triplets_csv(args.triplets, out_path):
            return 0
        return 1

    from app.services.ai.ranking import NUM_FEATURES

    np.random.seed(42)
    n = args.samples
    # Synthetic features: num_faces, avg_face_area_pct, quality_score, avg_smile, max_identity_sim,
    # sharpness, rule_min_faces, rule_max_faces, has_must_include, face_coverage, max_face_area_pct,
    # num_must_include, rule_min_quality, bias
    X = np.zeros((n, NUM_FEATURES), dtype=np.float32)
    X[:, 0] = np.random.randint(0, 6, n)  # num_faces
    X[:, 1] = np.random.uniform(0, 25, n)
    X[:, 2] = np.random.uniform(0, 1, n)
    X[:, 3] = np.random.uniform(0, 1, n)
    X[:, 4] = np.random.uniform(0, 1, n)
    X[:, 5] = np.random.uniform(0, 1, n)
    X[:, 6] = np.random.randint(0, 3, n)
    X[:, 7] = np.random.randint(0, 6, n)
    X[:, 8] = np.random.choice([0, 1], n)
    X[:, 9] = np.random.uniform(0, 1, n)
    X[:, 10] = np.random.uniform(0, 20, n)
    X[:, 11] = np.random.randint(0, 3, n)
    X[:, 12] = np.random.uniform(0, 0.5, n)
    X[:, 13] = 1.0

    # Target: hybrid-like score so model approximates existing behavior until real labels exist
    y = (
        X[:, 2] * 0.25 +  # quality
        X[:, 3] * 0.25 +  # smile
        X[:, 4] * 0.35 +  # identity
        X[:, 5] * 0.15 +  # sharpness
        np.clip(X[:, 1] / 30.0, 0, 1) * 0.1  # face prominence
    ).astype(np.float32)

    dtrain = xgb.DMatrix(X, label=y)
    params = {
        "objective": "reg:squarederror",
        "max_depth": 4,
        "eta": 0.1,
        "nthread": 4,
    }
    model = xgb.train(params, dtrain, num_boost_round=50)
    model.save_model(out_path)
    print(f"Saved ranking model to {out_path}. Set RANKING_MODEL_PATH to use it.")
    return 0


if __name__ == "__main__":
    exit(main())
