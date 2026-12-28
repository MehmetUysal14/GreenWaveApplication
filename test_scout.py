import pandas as pd

from scout_vehicles import rank_candidates


def test_rank_candidates_filters_and_sorts():
    trips = pd.DataFrame({
        "id": ["a", "b", "c", "d"], "depart": [10, 20, 30, 40],
        "duration": [200.0, 220.0, 100.0, 300.0], "route_length": [2500, 3000, 900, 4000],
        "stops": [1.0, 2.0, 3.0, 0.0], "waiting_time": [5.0, 12.0, 9.0, 0.0],
    })
    pv = {"a": {"requests": 9, "glide": 4, "first_glide_t": 50.0},
          "b": {"requests": 8, "glide": 3, "first_glide_t": 60.0},
          "c": {"requests": 7, "glide": 9, "first_glide_t": 40.0},
          "d": {"requests": 6, "glide": 8, "first_glide_t": 70.0}}
    out = rank_candidates(trips, pv)
    assert list(out["id"]) == ["b", "a"]
    assert rank_candidates(trips, {}).empty
