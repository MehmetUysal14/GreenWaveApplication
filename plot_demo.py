from __future__ import annotations

import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

LIGHT_COLORS = {"G": "#2ecc71", "g": "#2ecc71", "y": "#f1c40f", "Y": "#f1c40f", "r": "#e74c3c", "R": "#e74c3c"}


def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["recommended_kmh"] = pd.to_numeric(df["recommended_kmh"], errors="coerce")
    return df


def summary_for(trace_path: str) -> dict | None:
    p = trace_path.replace("_trace.csv", "_summary.json")
    return json.load(open(p, encoding="utf-8")).get("trip") if os.path.exists(p) else None


def main(base_path: str, glosa_path: str) -> None:
    base, glosa = load(base_path), load(glosa_path)
    fig, axes = plt.subplots(2, 1, figsize=(9, 6.5), sharex=True)

    for ax, df, title, path in ((axes[0], base, "GLOSA kapalı (baseline)", base_path),
                                (axes[1], glosa, "GLOSA açık", glosa_path)):
        ax.plot(df["t"], df["speed_kmh"], color="#34495e", lw=2, label="hız")
        rec = df[df["applied"] == 1]
        if not rec.empty:
            ax.scatter(rec["t"], rec["recommended_kmh"], s=10, color="#3498db", label="uygulanan öneri")
        for _, r in df.iterrows():
            c = LIGHT_COLORS.get(str(r["light"]))
            if c:
                ax.axvspan(r["t"] - 0.5, r["t"] + 0.5, ymin=0, ymax=0.04, color=c, lw=0)
        trip = summary_for(path)
        sub = f"  (durma {trip['stops']:.0f}, bekleme {trip['waiting_time']:.0f} sn, süre {trip['duration']:.0f} sn)" if trip else ""
        ax.set_title(title + sub, fontsize=11, loc="left")
        ax.set_ylabel("hız (km/h)")
        ax.set_ylim(0, 65)
        ax.grid(alpha=0.25)
        ax.legend(loc="upper right", fontsize=8)
    axes[1].set_xlabel("simülasyon zamanı (sn)  |  alt şerit: sıradaki ışığın rengi")
    fig.tight_layout()
    veh = os.path.basename(glosa_path).split("_veh")[-1].replace("_trace.csv", "")
    out = os.path.join(os.path.dirname(glosa_path) or ".", f"case_study_veh{veh}.png")
    fig.savefig(out, dpi=160)
    print("Şekil kaydedildi:", out)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
