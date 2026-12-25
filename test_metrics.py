import numpy as np
import pytest

from metrics import (
    aggregate_over_seeds,
    is_equipped,
    load_tripinfo,
    paired_frame,
    summarize_pairs,
)


def _write_tripinfo(path, rows):
    """rows: (id, depart, duration, waiting, loss, wcount, fuel_mg)"""
    lines = ['<?xml version="1.0"?>', "<tripinfos>"]
    for vid, dep, dur, wait, loss, wc, fuel in rows:
        lines.append(
            f'<tripinfo id="{vid}" depart="{dep}" duration="{dur}" routeLength="500" '
            f'waitingTime="{wait}" waitingCount="{wc}" timeLoss="{loss}" vaporized="">'
            f'<emissions CO_abs="1" fuel_abs="{fuel}"/></tripinfo>'
        )
    lines.append("</tripinfos>")
    path.write_text("\n".join(lines), encoding="utf-8")


def test_load_tripinfo_parses_fuel_and_units(tmp_path):
    p = tmp_path / "t.xml"
    _write_tripinfo(p, [("v1", 10, 60, 12, 20, 2, 74000)])
    df = load_tripinfo(str(p))
    assert df.loc[0, "fuel_l"] == pytest.approx(0.1)  # 74000 mg / 740000
    assert df.loc[0, "stops"] == 2
    assert df.loc[0, "waiting_time"] == 12


def test_vaporized_vehicles_skipped(tmp_path):
    p = tmp_path / "t.xml"
    p.write_text(
        '<tripinfos><tripinfo id="a" depart="0" duration="1" vaporized="teleport"/>'
        '<tripinfo id="b" depart="0" duration="1" vaporized=""/></tripinfos>'
    )
    assert list(load_tripinfo(str(p))["id"]) == ["b"]


def test_is_equipped_deterministic_and_rate():
    ids = [str(i) for i in range(5000)]
    a = [is_equipped(505, i, 0.2) for i in ids]
    b = [is_equipped(505, i, 0.2) for i in ids]
    assert a == b
    assert abs(np.mean(a) - 0.2) < 0.02
    assert a != [is_equipped(606, i, 0.2) for i in ids]  # seed'e bağlı


def test_aa_comparison_is_exactly_zero(tmp_path):
    p = tmp_path / "t.xml"
    _write_tripinfo(p, [(str(i), i, 60 + i, i % 5, 10 + i % 7, i % 3, 70000) for i in range(50)])
    df = load_tripinfo(str(p))
    m = paired_frame(df, df, seed=1, penetration=0.2)
    assert len(m) == 50
    assert (m["gain_waiting_time"].abs() == 0).all()
    s = summarize_pairs(m)
    assert (s["gain_mean"].abs() < 1e-12).all()


def test_only_common_vehicles_compared(tmp_path):
    a, b = tmp_path / "a.xml", tmp_path / "b.xml"
    _write_tripinfo(a, [("1", 0, 60, 10, 20, 1, 70000), ("2", 0, 60, 10, 20, 1, 70000)])
    _write_tripinfo(b, [("2", 0, 50, 4, 14, 1, 70000), ("3", 0, 60, 10, 20, 1, 70000)])
    m = paired_frame(load_tripinfo(str(a)), load_tripinfo(str(b)), 1, 0.5)
    assert list(m["id"]) == ["2"]
    assert m.loc[m.index[0], "gain_waiting_time"] == 6
    assert m.loc[m.index[0], "gain_duration"] == 10


def test_gain_sign_and_pct(tmp_path):
    a, b = tmp_path / "a.xml", tmp_path / "b.xml"
    _write_tripinfo(a, [(str(i), 0, 100, 20, 30, 1, 70000) for i in range(40)])
    _write_tripinfo(b, [(str(i), 0, 90, 10, 25, 1, 70000) for i in range(40)])
    m = paired_frame(load_tripinfo(str(a)), load_tripinfo(str(b)), 3, 0.3)
    s = summarize_pairs(m).query("group == 'all' and metric == 'waiting_time'").iloc[0]
    assert s["gain_mean"] == pytest.approx(10)
    assert s["gain_pct"] == pytest.approx(50)  # 20 -> 10
    assert s["win_rate"] == 1.0 and s["lose_rate"] == 0.0
    assert s["ci_lo"] <= 10 <= s["ci_hi"]


def test_aggregate_over_seeds():
    import pandas as pd

    rows = [
        {"group": "all", "metric": "fuel_l", "gain_pct": g}
        for g in (1.0, 2.0, 3.0, -0.5, 1.5)
    ]
    out = aggregate_over_seeds(pd.DataFrame(rows)).iloc[0]
    assert out["n_seeds"] == 5
    assert out["gain_pct_mean"] == pytest.approx(1.4)
    assert out["seeds_positive"] == 4
    assert out["ci95_lo"] < out["gain_pct_mean"] < out["ci95_hi"]
