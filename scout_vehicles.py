from __future__ import annotations

import argparse
import os

import pandas as pd

from metrics import load_tripinfo
from run_episode import GlosaParams, episode_done, run_episode


def rank_candidates(trips: pd.DataFrame, per_vehicle: dict, min_duration: float = 150.0,
                    min_glide: int = 3, top: int = 10) -> pd.DataFrame:
    pv = pd.DataFrame.from_dict(per_vehicle, orient="index")
    if pv.empty:
        return pv
    pv.index.name = "id"
    df = trips.merge(pv.reset_index(), on="id", how="inner")
    df = df[(df["duration"] >= min_duration) & (df["glide"] >= min_glide) & (df["stops"] >= 1)]
    df = df.sort_values(["stops", "glide", "duration"], ascending=False)
    cols = ["id", "depart", "duration", "route_length", "stops", "waiting_time",
            "glide", "first_glide_t", "requests"]
    return df[cols].head(top).reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=2001)
    ap.add_argument("--scale", type=float, default=1.2)
    ap.add_argument("--out-dir", default="results_demo")
    ap.add_argument("--min-duration", type=float, default=150.0, help="asgari yolculuk süresi (sn)")
    ap.add_argument("--min-glide", type=int, default=3, help="asgari DECELERATE_GLIDE öneri sayısı")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    base_p = os.path.join(args.out_dir, f"scout_seed{args.seed}_baseline.xml")
    scout_p = os.path.join(args.out_dir, f"scout_seed{args.seed}_noapply.xml")
    if not episode_done(base_p):
        print("Baseline koşuluyor...")
        run_episode(args.seed, False, base_p, scale=args.scale)
    print("Öneri taraması koşuluyor (öneriler hesaplanır, uygulanmaz)...")
    meta = run_episode(args.seed, True, scout_p, scale=args.scale, penetration=1.0,
                       params=GlosaParams(apply_actions=()), log_per_vehicle=True)

    base, scout = load_tripinfo(base_p), load_tripinfo(scout_p)
    both = base.merge(scout, on="id", suffixes=("_b", "_s"))
    diff = (both["duration_b"] - both["duration_s"]).abs().max()
    print(f"Doğrulama: tarama trafiği baseline ile {'AYNI' if diff < 1e-9 else 'FARKLI (max fark %.2f sn)' % diff}")
    if diff >= 1e-9:
        print("  UYARI: tarama koşusu trafiği değiştirmiş; öneri yeniden üretimi garanti edilemez.")

    cand = rank_candidates(base, meta["per_vehicle"], args.min_duration, args.min_glide)
    if cand.empty:
        raise SystemExit("Uygun aday yok; --min-glide veya --min-duration değerlerini düşürün.")
    out = os.path.join(args.out_dir, f"candidates_seed{args.seed}.csv")
    cand.to_csv(out, index=False)
    pd.set_option("display.width", 160)
    print("\n=== Gösterime uygun adaylar (baseline'da duruyor, GLOSA önerisi alacak) ===")
    print(cand.round(1).to_string(index=False))
    best = cand.iloc[0]["id"]
    print(f"\nCanlı demo için:\n  python demo_driver.py --seed {args.seed} --vehicle {best}")
    print(f"Vaka çalışması için:\n  python demo_driver.py --seed {args.seed} --vehicle {best} --no-glosa --no-push --delay 0"
          f"\n  python demo_driver.py --seed {args.seed} --vehicle {best} --no-push --delay 0")
    print(f"\nTablo: {out}")


if __name__ == "__main__":
    main()
