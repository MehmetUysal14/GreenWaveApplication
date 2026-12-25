"""Araç başına ölçüm ve eşleştirilmiş (paired) GLOSA karşılaştırması.

Neden bu modül var?
- Eski metrik her adımda `getWaitingTime` topluyordu. Bu değer aracın o anki
  kesintisiz bekleme süresi olduğundan toplam, bekleme süresinin karesiyle
  orantılı büyüyordu ve tek bir uzun bekleme sonucu domine ediyordu.
- Burada SUMO'nun `tripinfo` çıktısı kullanılır: seferini tamamlayan her araç
  için bir satır (süre, bekleme, zaman kaybı, durma sayısı, yakıt).
- Karşılaştırma aynı seed'de, aynı araç kimliği üzerinden yapılır.

Kazanç tanımı: gain = baseline - glosa  (pozitif = GLOSA daha iyi).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
import zlib

import numpy as np
import pandas as pd
from scipy import stats

FUEL_MG_PER_L = 740_000.0  # 740 g/L benzin yoğunluğu -> mg başına litre

# metrik -> "berabere" sayılacak mutlak fark
METRICS: dict[str, float] = {
    "waiting_time": 1.0,  # sn
    "time_loss": 1.0,     # sn
    "duration": 1.0,      # sn
    "stops": 0.5,         # adet
    "fuel_l": 5e-4,       # litre
}

GROUPS = ("all", "equipped", "others")


def is_equipped(seed: int, veh_id: str, penetration: float) -> bool:
    """Aracın GLOSA kullanıcısı olup olmadığı: yalnızca (seed, araç kimliği)'ne bağlı.

    Eski kodda donanım ataması, aracın ilk görüldüğü sıraya göre rng'den
    çekiliyordu. Baseline ve GLOSA koşularında araçlar farklı sırada
    göründüğünde seçilen küme de farklı olabilirdi. Kimlik tabanlı hash bu
    sorunu ortadan kaldırır: aynı araç her koşuda aynı gruba düşer.
    """
    h = zlib.crc32(f"{seed}:{veh_id}".encode("utf-8")) / 2**32
    return h < penetration


def load_tripinfo(path: str) -> pd.DataFrame:
    """tripinfo XML -> araç başına bir satır.

    Yakıt için SUMO'yu `--device.emissions.probability 1` ile çalıştırmak gerekir
    (her tripinfo kaydına <emissions fuel_abs=.../> alt elemanı eklenir, mg).
    """
    rows = []
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag != "tripinfo":
            continue
        if el.get("vaporized"):  # yoldan silinen araç, seferi tamamlamadı
            el.clear()
            continue
        em = el.find("emissions")
        fuel_mg = (
            float(em.get("fuel_abs"))
            if em is not None and em.get("fuel_abs") is not None
            else np.nan
        )
        rows.append(
            {
                "id": el.get("id"),
                "depart": float(el.get("depart")),
                "duration": float(el.get("duration")),
                "route_length": float(el.get("routeLength", "nan")),
                "waiting_time": float(el.get("waitingTime", "nan")),
                "time_loss": float(el.get("timeLoss", "nan")),
                "stops": float(el.get("waitingCount", "nan")),
                "fuel_l": fuel_mg / FUEL_MG_PER_L,
            }
        )
        el.clear()
    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError(f"{path}: tripinfo kaydı yok (koşu erken mi bitti?)")
    return df


def paired_frame(
    base: pd.DataFrame,
    glosa: pd.DataFrame,
    seed: int,
    penetration: float,
    depart_before: float | None = None,
) -> pd.DataFrame:
    """Her iki koşuda da seferini tamamlayan araçların birleşik tablosu."""
    m = base.merge(glosa, on="id", suffixes=("_base", "_glosa"), how="inner")
    if depart_before is not None:
        m = m[m["depart_base"] < depart_before].copy()
    m["equipped"] = [is_equipped(seed, i, penetration) for i in m["id"]]
    for k in METRICS:
        m[f"gain_{k}"] = m[f"{k}_base"] - m[f"{k}_glosa"]
    return m


def _group_mask(m: pd.DataFrame, group: str) -> pd.Series:
    if group == "all":
        return pd.Series(True, index=m.index)
    if group == "equipped":
        return m["equipped"]
    if group == "others":
        return ~m["equipped"]
    raise ValueError(group)


def summarize_pairs(m: pd.DataFrame, n_boot: int = 2000, rng_seed: int = 0) -> pd.DataFrame:
    """Gruplara (all/equipped/others) ve metriklere göre özet satırları."""
    rng = np.random.default_rng(rng_seed)
    out = []
    for group in GROUPS:
        sub = m[_group_mask(m, group)]
        for k, tol in METRICS.items():
            d = sub[[f"{k}_base", f"{k}_glosa", f"gain_{k}"]].dropna()
            n = len(d)
            if n == 0:
                continue
            g = d[f"gain_{k}"].to_numpy()
            base_mean = d[f"{k}_base"].mean()
            idx = rng.integers(0, n, size=(n_boot, n))
            boot = g[idx].mean(axis=1)
            out.append(
                {
                    "group": group,
                    "metric": k,
                    "n": n,
                    "base_mean": base_mean,
                    "glosa_mean": d[f"{k}_glosa"].mean(),
                    "gain_mean": g.mean(),
                    "gain_pct": g.mean() / base_mean * 100 if base_mean > 0 else np.nan,
                    "gain_median": float(np.median(g)),
                    "ci_lo": float(np.percentile(boot, 2.5)),
                    "ci_hi": float(np.percentile(boot, 97.5)),
                    "win_rate": float((g > tol).mean()),
                    "lose_rate": float((g < -tol).mean()),
                }
            )
    return pd.DataFrame(out)


def aggregate_over_seeds(per_seed: pd.DataFrame) -> pd.DataFrame:
    """Seed'ler arası özet: yüzde kazancın ortalaması, std, %95 t-güven aralığı."""
    rows = []
    for (group, metric), s in per_seed.groupby(["group", "metric"]):
        x = s["gain_pct"].dropna().to_numpy()
        n = len(x)
        if n == 0:
            continue
        mean = x.mean()
        std = x.std(ddof=1) if n > 1 else np.nan
        if n > 1:
            half = stats.t.ppf(0.975, n - 1) * std / np.sqrt(n)
        else:
            half = np.nan
        rows.append(
            {
                "group": group,
                "metric": metric,
                "n_seeds": n,
                "gain_pct_mean": mean,
                "gain_pct_std": std,
                "ci95_lo": mean - half,
                "ci95_hi": mean + half,
                "seeds_positive": int((x > 0).sum()),
            }
        )
    return pd.DataFrame(rows)
