"""GLOSA parametre taraması: AYAR seed'lerinde çalışır, test seed'lerine dokunmaz.

Örnek (C# API açık, motor parametreleri destekleniyorsa):
    python sweep.py --seeds 11 22 33 44 55 66 --apply-actions DECELERATE_GLIDE ^
        --grid activation_dist=150,250 min_eco_kmh=35,25

Her kombinasyon için tüm seed'ler koşulur; baseline her seed için bir kez koşulur.
Çıktı: results_sweep/sweep_results.csv ve ekrana özet tablo.

UYARI: ASP.NET varsayılan olarak bilinmeyen JSON alanlarını sessizce yok sayar.
C# tarafı min_eco_kmh / buffer / max_lane_veh'i okumuyorsa tarama hiçbir şeyi
değiştirmez. Bu yüzden başlangıçta duyarlılık kontrolü yapılır.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import random

import pandas as pd
import requests

from metrics import aggregate_over_seeds, load_tripinfo, paired_frame, summarize_pairs
from run_episode import APPLY_ACTIONS, GlosaParams, episode_done, run_episode

CASTERS = {
    "activation_dist": float,
    "slowdown_sec": float,
    "min_eco_kmh": float,
    "safety_buffer_sec": float,
    "max_lane_veh": int,
}
ENGINE_KEYS = {"min_eco_kmh", "safety_buffer_sec", "max_lane_veh"}
WIRE_NAMES = {
    "min_eco_kmh": ("minEcoSpeedMps", lambda v: v / 3.6),
    "safety_buffer_sec": ("safetyBufferSec", lambda v: v),
    "max_lane_veh": ("maxLaneVehCount", lambda v: v),
}


def parse_grid(items: list[str]) -> dict[str, list]:
    grid = {}
    for it in items:
        k, vals = it.split("=")
        if k not in CASTERS:
            raise SystemExit(f"Bilinmeyen parametre: {k}. Geçerli: {sorted(CASTERS)}")
        grid[k] = [CASTERS[k](v) for v in vals.split(",")]
    return grid


def _probe_requests(n: int = 400) -> list[dict]:
    rng = random.Random(0)
    here = os.path.dirname(os.path.abspath(__file__))
    tls, lane = "t0", "l0"
    mp = os.path.join(here, "GlosaApi", "model_mapping.json")
    if os.path.exists(mp):
        m = json.load(open(mp, encoding="utf-8"))
        tls, lane = next(iter(m["tls_to_code"])), next(iter(m["lane_to_code"]))
    reqs = []
    for i in range(n):
        reqs.append({
            "vehicleId": f"p{i}", "tlsId": tls, "laneId": lane,
            "distanceToJunctionMeters": rng.uniform(40, 150),
            "currentSpeedMps": rng.uniform(6, 13.5), "maxAllowedSpeedMps": 13.89,
            "currentPhase": rng.randint(0, 3), "phaseElapsedSec": rng.randint(1, 40),
            "laneVehCount": rng.randint(0, 5), "laneHaltingCount": 0,
            "laneMeanSpeed": rng.uniform(3, 13), "laneOccupancy": rng.uniform(0, 40),
            "competingVehCount": rng.randint(0, 8), "competingHaltingCount": rng.randint(0, 5),
            "isCurrentlyGreen": False,
        })
    return reqs


def api_sensitivity_check(api_url: str, grid: dict[str, list]) -> None:
    """Her motor parametresi için: değer değişince aksiyon dağılımı değişiyor mu?"""
    base = _probe_requests()

    def dist(extra: dict) -> dict:
        r = requests.post(f"{api_url}/glosa/advise-batch",
                          json=[{**q, **extra} for q in base], timeout=10)
        r.raise_for_status()
        return pd.Series([x["advisoryAction"] for x in r.json()]).value_counts().to_dict()

    ref = dist({})
    for key in ENGINE_KEYS & set(grid):
        wire, conv = WIRE_NAMES[key]
        changed = False
        for v in grid[key]:
            if dist({wire: conv(v)}) != ref:
                changed = True
        print(f"  duyarlılık [{key}]: {'OK, API parametreyi kullanıyor' if changed else 'DEĞİŞİM YOK'}")
        if not changed:
            raise SystemExit(
                f"C# API '{wire}' alanını kullanmıyor görünüyor; tarama anlamsız olur. "
                "GlosaContracts.cs / GlosaAdvisoryEngine.cs değişikliğini ve API'nin "
                "yeniden başlatıldığını kontrol edin.")


def fmt(row) -> str:
    return f"{row.gain_pct_mean:+.2f} [{row.ci95_lo:+.2f}, {row.ci95_hi:+.2f}]"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[11, 22, 33, 44, 55, 66])
    ap.add_argument("--scale", type=float, default=1.2)
    ap.add_argument("--penetration", type=float, default=0.20)
    ap.add_argument("--out-dir", default="results_sweep")
    ap.add_argument("--grid", nargs="+", required=True, help="ör. activation_dist=150,250 min_eco_kmh=35,25")
    ap.add_argument("--apply-actions", nargs="+", default=["DECELERATE_GLIDE"], choices=list(APPLY_ACTIONS))
    ap.add_argument("--api-url", default=GlosaParams.api_url)
    args = ap.parse_args()

    grid = parse_grid(args.grid)
    os.makedirs(args.out_dir, exist_ok=True)
    if ENGINE_KEYS & set(grid):
        print("API duyarlılık kontrolü...")
        api_sensitivity_check(args.api_url, grid)

    rows = []
    keys = list(grid)
    for combo in itertools.product(*(grid[k] for k in keys)):
        cfg = dict(zip(keys, combo))
        tag = "_".join(f"{k}-{v}" for k, v in cfg.items())
        params = GlosaParams(apply_actions=tuple(args.apply_actions), api_url=args.api_url, **cfg)
        print(f"\n### Yapılandırma: {cfg}")
        per_seed, advised, glides = [], [], []
        for seed in args.seeds:
            base_p = os.path.join(args.out_dir, f"seed{seed}_scale{args.scale}_baseline.xml")
            glosa_p = os.path.join(
                args.out_dir, f"seed{seed}_scale{args.scale}_pen{int(args.penetration*100)}_{tag}_glosa.xml")
            if not episode_done(base_p):
                run_episode(seed, False, base_p, scale=args.scale)
            if not episode_done(glosa_p):
                meta = run_episode(seed, True, glosa_p, scale=args.scale,
                                   penetration=args.penetration, params=params)
                if meta["api_errors"]:
                    print(f"  UYARI seed {seed}: {meta['api_errors']} API hatası")
            meta = json.load(open(glosa_p + ".meta.json", encoding="utf-8"))
            advised.append(meta["advised_vehicles"])
            glides.append(meta["actions"].get("DECELERATE_GLIDE", 0))
            m = paired_frame(load_tripinfo(base_p), load_tripinfo(glosa_p), seed, args.penetration)
            s = summarize_pairs(m)
            s.insert(0, "seed", seed)
            per_seed.append(s)
        agg = aggregate_over_seeds(pd.concat(per_seed, ignore_index=True))
        for r in agg.itertuples():
            rows.append({**cfg, "group": r.group, "metric": r.metric, "n_seeds": r.n_seeds,
                         "gain_pct_mean": r.gain_pct_mean, "ci95_lo": r.ci95_lo, "ci95_hi": r.ci95_hi,
                         "seeds_positive": r.seeds_positive, "mean_advised_vehicles": sum(advised)/len(advised),
                         "mean_glide_actions": sum(glides)/len(glides)})

    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(args.out_dir, "sweep_results.csv"), index=False)

    pd.set_option("display.width", 220)
    titles = {"equipped": "DONANIMLI araçlar (öneri alanlar)",
              "others": "DONANIMSIZ araçlar (yayılma etkisi)",
              "all": "TÜM araçlar (ağ geneli)"}
    for grp in ("equipped", "others", "all"):
        print(f"\n=== {titles[grp]}: kazanç % [%95 GA], pozitif = iyi ===")
        sub = res[res.group == grp]
        table = []
        for cfg_vals, g in sub.groupby(keys):
            cfg_vals = cfg_vals if isinstance(cfg_vals, tuple) else (cfg_vals,)
            line = dict(zip(keys, cfg_vals))
            for r in g.itertuples():
                if r.metric in ("stops", "waiting_time", "time_loss", "fuel_l"):
                    line[r.metric] = fmt(r)
            line["glide/seed"] = int(g.mean_glide_actions.iloc[0])
            table.append(line)
        print(pd.DataFrame(table).to_string(index=False))


if __name__ == "__main__":
    main()
