"""Yeşile kalan süre modeli: yoğunluk dengeli bölme, baseline'lar, ölçek bazlı rapor.

Önceki sürümün sorunu: koşular ölçek sıralı numaralandığı için run_id'ye göre
%70/15/15 bölme, test kümesini yalnızca ölçek 1.8 koşularından oluşturuyordu ve
eğitimde 1.8 hiç yoktu. Burada bölme seed'e göre yapılır: her yoğunluk seviyesi
hem eğitimde, hem doğrulamada, hem testte bulunur.

Kullanım:
    python train_model.py                    # seed bazlı bölme + ONNX dışa aktarma
    python train_model.py --split legacy     # eski bölme (karşılaştırma için)
    python train_model.py --no-onnx          # yalnızca değerlendir
"""
from __future__ import annotations

import argparse
import json
import os

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(SCRIPT_DIR, "actuated_spat_dataset.csv")
ONNX_OUTPUT_PATH = os.path.join(SCRIPT_DIR, "spat_lgbm_model.onnx")
MAPPING_OUTPUT_PATH = os.path.join(SCRIPT_DIR, "model_mapping.json")
REPORT_PATH = os.path.join(SCRIPT_DIR, "model_report.json")

VAL_SEEDS = {303}
TEST_SEEDS = {404}
MAX_TTG = 120  # sn: bundan uzak yeşiller etiketlenmez

FEATURES = [
    "tls_code", "lane_code", "current_phase", "phase_elapsed_sec",
    "lane_veh_count", "lane_halting_count", "lane_mean_speed", "lane_occupancy",
    "competing_veh_count", "competing_halting_count",
]


def compute_time_to_green(df: pd.DataFrame) -> pd.DataFrame:
    """(run_id, tls_id, lane_id) başına gelecekteki ilk yeşile kalan süre."""
    df = df.sort_values(["run_id", "tls_id", "lane_id", "sim_time"]).reset_index(drop=True)
    df["next_green_time"] = np.where(df["is_green"] == 1, df["sim_time"], np.nan)
    df["next_green_time"] = df.groupby(["run_id", "tls_id", "lane_id"])["next_green_time"].bfill()
    df["time_to_green"] = df["next_green_time"] - df["sim_time"]
    keep = (df["is_green"] == 0) & df["time_to_green"].notna() & (df["time_to_green"] <= MAX_TTG)
    return df[keep].copy()


def split(df: pd.DataFrame, mode: str):
    if mode == "legacy":  # eski davranış: run_id sırasına göre
        runs = sorted(df["run_id"].unique())
        n = len(runs)
        tr, va = runs[: int(n * 0.7)], runs[int(n * 0.7): int(n * 0.85)]
        te = runs[int(n * 0.85):]
        return (df[df.run_id.isin(tr)], df[df.run_id.isin(va)], df[df.run_id.isin(te)])
    held = VAL_SEEDS | TEST_SEEDS
    return (
        df[~df.seed.isin(held)],
        df[df.seed.isin(VAL_SEEDS)],
        df[df.seed.isin(TEST_SEEDS)],
    )


def scores(y, p) -> dict:
    err = np.abs(np.asarray(y) - np.asarray(p))
    return {
        "mae": float(err.mean()),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "within3s": float((err <= 3.0).mean()),
    }


def lookup_baseline(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """(tls, faz, geçen süre) bazında eğitim medyanı: basit tablo baseline'ı."""
    keys = ["tls_code", "current_phase", "phase_elapsed_sec"]
    table = train.groupby(keys)["time_to_green"].median().rename("pred").reset_index()
    merged = test[keys].merge(table, on=keys, how="left")
    return merged["pred"].fillna(train["time_to_green"].median()).to_numpy()


def report(name: str, test: pd.DataFrame, pred: np.ndarray, store: dict) -> None:
    store[name] = {"overall": scores(test["time_to_green"], pred), "by_scale": {}}
    for sc, g in test.assign(_p=pred).groupby("traffic_scale"):
        store[name]["by_scale"][str(sc)] = scores(g["time_to_green"], g["_p"])
    o = store[name]["overall"]
    print(f"{name:28s} MAE {o['mae']:.2f}  RMSE {o['rmse']:.2f}  ±3sn %{o['within3s']*100:.1f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["seed", "legacy"], default="seed")
    ap.add_argument("--no-onnx", action="store_true")
    args = ap.parse_args()

    df = pd.read_csv(CSV_PATH)
    tls_cat = df["tls_id"].astype("category")
    lane_cat = df["lane_id"].astype("category")
    df["tls_code"] = tls_cat.cat.codes
    df["lane_code"] = lane_cat.cat.codes

    mapping = {
        "features": FEATURES,
        "tls_to_code": {str(n): int(c) for c, n in enumerate(tls_cat.cat.categories)},
        "lane_to_code": {str(n): int(c) for c, n in enumerate(lane_cat.cat.categories)},
    }

    lab = compute_time_to_green(df)
    train, val, test = split(lab, args.split)
    print(f"Bölme: {args.split} | train {len(train):,} | val {len(val):,} | test {len(test):,}")
    print("Test ölçekleri:", sorted(test.traffic_scale.unique()),
          "| Train ölçekleri:", sorted(train.traffic_scale.unique()))

    X = lambda d: d[FEATURES].astype(np.float32)
    results: dict = {"split": args.split}

    report("Baseline: 45sn - geçen", test,
           np.maximum(1.0, 45.0 - test["phase_elapsed_sec"].values), results)
    report("Baseline: eğitim ortalaması", test,
           np.full(len(test), train["time_to_green"].mean()), results)
    report("Baseline: tablo medyanı", test, lookup_baseline(train, test), results)

    model = lgb.LGBMRegressor(
        n_estimators=600, learning_rate=0.05, num_leaves=31,
        subsample_for_bin=50000, random_state=42, n_jobs=-1, verbose=-1,
    )
    model.fit(
        X(train), train["time_to_green"].astype(np.float32),
        eval_set=[(X(val), val["time_to_green"].astype(np.float32))],
        callbacks=[lgb.early_stopping(stopping_rounds=40, verbose=False)],
    )
    results["best_iteration"] = int(model.best_iteration_ or model.n_estimators)
    report("LightGBM", test, model.predict(X(test)), results)

    print("\nLightGBM ölçek bazında (test):")
    for sc, s in results["LightGBM"]["by_scale"].items():
        print(f"  ölçek {sc}: MAE {s['mae']:.2f}  RMSE {s['rmse']:.2f}  ±3sn %{s['within3s']*100:.1f}")

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    if args.no_onnx:
        return
    from onnxmltools.convert import convert_lightgbm
    from onnxmltools.convert.common.data_types import FloatTensorType

    with open(MAPPING_OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(mapping, f, indent=2, ensure_ascii=False)
    onnx_model = convert_lightgbm(
        model, initial_types=[("float_input", FloatTensorType([None, len(FEATURES)]))],
        target_opset=12,
    )
    with open(ONNX_OUTPUT_PATH, "wb") as f:
        f.write(onnx_model.SerializeToString())
    print(f"\nONNX ve mapping kaydedildi -> {ONNX_OUTPUT_PATH}")


if __name__ == "__main__":
    main()
