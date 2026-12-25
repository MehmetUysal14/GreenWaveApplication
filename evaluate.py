"""Çoklu seed GLOSA değerlendirmesi: araç başına, eşleştirilmiş ölçüm.

Kullanım (C# API çalışırken):
    python evaluate.py                               # 5 test seed'i, %20 penetrasyon
    python evaluate.py --seeds 505 606 707 808 909 1010 1111 1212
    python evaluate.py --penetration 0.5 --reuse     # baseline dosyalarını yeniden kullan
    python evaluate.py --aa-test                     # düzenek doğrulaması (API gerekmez)

Çıktılar `results/` altında: tripinfo dosyaları, per_seed.csv, summary.csv.
"""
from __future__ import annotations

import argparse
import json
import os

import pandas as pd

from metrics import (
    aggregate_over_seeds,
    load_tripinfo,
    paired_frame,
    summarize_pairs,
    METRICS,
)
from run_episode import APPLY_ACTIONS, GlosaParams, episode_done, run_episode

DEFAULT_SEEDS = [505, 606, 707, 808, 999]  # eğitimde (42-404) kullanılmayan seed'ler


def _paths(out_dir: str, seed: int, scale: float, pen: float, tag: str = "") -> tuple[str, str]:
    base = os.path.join(out_dir, f"seed{seed}_scale{scale}_baseline.xml")
    suffix = f"_{tag}" if tag else ""
    glosa = os.path.join(
        out_dir, f"seed{seed}_scale{scale}_pen{int(round(pen * 100))}{suffix}_glosa.xml")
    return base, glosa


def aa_test(args) -> None:
    """GLOSA kapalı iki özdeş koşu: araç başına fark TAM sıfır olmalı."""
    seed = args.seeds[0]
    a = os.path.join(args.out_dir, "aa_a.xml")
    b = os.path.join(args.out_dir, "aa_b.xml")
    run_episode(seed, False, a, scale=args.scale, gui=args.gui)
    run_episode(seed, False, b, scale=args.scale, gui=args.gui)
    m = paired_frame(load_tripinfo(a), load_tripinfo(b), seed, args.penetration)
    print(f"A/A testi | seed {seed} | eşleşen araç: {len(m)}")
    ok = True
    for k in METRICS:
        mx = m[f"gain_{k}"].abs().max()
        print(f"  {k:13s} max |fark| = {mx:.6g}")
        ok &= bool(mx < 1e-9)
    print("SONUÇ:", "GEÇTİ" if ok else "KALDI (koşular deterministik değil, deney düzeneğini incele)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=DEFAULT_SEEDS)
    ap.add_argument("--scale", type=float, default=1.2)
    ap.add_argument("--penetration", type=float, default=0.20)
    ap.add_argument("--out-dir", default="results")
    ap.add_argument("--depart-before", type=float, default=None,
                    help="yalnızca bu saniyeden önce kalkan araçları karşılaştır")
    ap.add_argument("--reuse", action="store_true", help="var olan tripinfo dosyalarını yeniden kullan")
    ap.add_argument("--aa-test", action="store_true")
    ap.add_argument("--gui", action="store_true")
    ap.add_argument("--activation-dist", type=float, default=GlosaParams.activation_dist)
    ap.add_argument("--slowdown-sec", type=float, default=GlosaParams.slowdown_sec)
    ap.add_argument("--apply-actions", nargs="+", default=list(APPLY_ACTIONS),
                    choices=list(APPLY_ACTIONS),
                    help="araca uygulanacak aksiyonlar (ablasyon: yalnızca DECELERATE_GLIDE gibi)")
    ap.add_argument("--min-eco-kmh", type=float, default=None)
    ap.add_argument("--buffer-sec", type=float, default=None)
    ap.add_argument("--max-lane-veh", type=int, default=None)
    ap.add_argument("--tag", default="", help="dosya adına eklenir; farklı ayarların sonuçları karışmasın")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    if args.aa_test:
        aa_test(args)
        return

    params = GlosaParams(activation_dist=args.activation_dist, slowdown_sec=args.slowdown_sec,
                         apply_actions=tuple(args.apply_actions), min_eco_kmh=args.min_eco_kmh,
                         safety_buffer_sec=args.buffer_sec, max_lane_veh=args.max_lane_veh)
    action_rows = []
    per_seed = []
    for seed in args.seeds:
        base_p, glosa_p = _paths(args.out_dir, seed, args.scale, args.penetration, args.tag)
        if not (args.reuse and episode_done(base_p)):
            print(f"[seed {seed}] baseline koşuluyor...")
            run_episode(seed, False, base_p, scale=args.scale, gui=args.gui)
        if not (args.reuse and episode_done(glosa_p)):
            print(f"[seed {seed}] GLOSA koşuluyor...")
            meta = run_episode(
                seed, True, glosa_p, scale=args.scale,
                penetration=args.penetration, params=params, gui=args.gui,
            )
            print(f"  istek: {meta['requests']} | öneri alan araç: {meta['advised_vehicles']} "
                  f"| aksiyonlar: {meta['actions']} | API hatası: {meta['api_errors']}")
            if meta["api_errors"] > 0:
                print("  UYARI: API hataları var, bu koşunun sonucu güvenilir olmayabilir.")

        with open(glosa_p + ".meta.json", encoding="utf-8") as f:
            meta = json.load(f)
        action_rows.append({"seed": seed, "requests": meta["requests"],
                            "advised_vehicles": meta["advised_vehicles"],
                            "api_errors": meta["api_errors"], **meta["actions"]})

        m = paired_frame(load_tripinfo(base_p), load_tripinfo(glosa_p),
                         seed, args.penetration, args.depart_before)
        s = summarize_pairs(m)
        s.insert(0, "seed", seed)
        per_seed.append(s)

    per_seed_df = pd.concat(per_seed, ignore_index=True)
    summary = aggregate_over_seeds(per_seed_df)
    sfx = f"_{args.tag}" if args.tag else ""
    per_seed_df.to_csv(os.path.join(args.out_dir, f"per_seed{sfx}.csv"), index=False)
    summary.to_csv(os.path.join(args.out_dir, f"summary{sfx}.csv"), index=False)

    pd.set_option("display.width", 160)
    show = summary[summary["group"].isin(["all", "equipped"])]
    actions_df = pd.DataFrame(action_rows).fillna(0)
    actions_df.to_csv(os.path.join(args.out_dir, f"actions{sfx}.csv"), index=False)
    acts = [c for c in ("STOP_REQUIRED", "CRUISE_GREEN", "DECELERATE_GLIDE", "MAINTAIN") if c in actions_df]
    tot = actions_df[acts].sum()
    print("\n=== Aksiyon dağılımı (tüm seed'ler) ===")
    print((tot / tot.sum() * 100).round(1).to_string(), f"\nAPI hataları: {int(actions_df['api_errors'].sum())}")

    print("\n=== Seed'ler arası özet (kazanç %, pozitif = GLOSA daha iyi) ===")
    print(show.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
