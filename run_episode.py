"""Tek bir SUMO koşusu: baseline veya GLOSA. Ölçümü SUMO'nun tripinfo çıktısına bırakır.

closed_loop_experiment.py ve multi_seed_glosa_eval.py içindeki kopya mantığın
yerine geçer. Davranış (lider araç seçimi, 150 m bölge, slowDown) önceki
multi_seed_glosa_eval.py ile aynıdır; yalnızca ölçüm ve donanım ataması değişti.
"""
from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import asdict, dataclass

import requests

from metrics import is_equipped
from sumo_env import find_sumo

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SUMO_CFG = os.path.join(SCRIPT_DIR, "osm.sumocfg")

APPLY_ACTIONS = ("DECELERATE_GLIDE", "MAINTAIN", "CRUISE_GREEN")


@dataclass
class GlosaParams:
    activation_dist: float = 150.0   # kavşağa bu kadar kala devreye girer (m)
    slowdown_sec: float = 0.5        # slowDown süresi (sn)
    api_url: str = "http://localhost:5050/api"
    api_timeout: float = 3.0         # ilk çağrıdaki JIT/ısınma gecikmesi için 1 sn yetmiyordu
    apply_actions: tuple = APPLY_ACTIONS  # hangi aksiyonlar araca uygulansın (ablasyon için)
    # C# motoru için isteğe bağlı geçersiz kılmalar (None = API varsayılanı):
    min_eco_kmh: float | None = None       # önerilebilecek en düşük hız
    safety_buffer_sec: float | None = None  # tahmine eklenen güvenlik tamponu
    max_lane_veh: int | None = None        # şeritte bu kadardan fazla araç varsa öneri verme


def episode_done(tripinfo_path: str) -> bool:
    """Koşu yalnızca meta.json yazıldıysa tamamlanmıştır (en son yazılan dosya bu).

    tripinfo dosyası SUMO başlar başlamaz oluşur; yarıda kesilen bir koşudan
    kalan dosya "tamamlandı" sayılmamalı.
    """
    p = os.path.abspath(tripinfo_path)
    return os.path.exists(p) and os.path.exists(p + ".meta.json")


def _remove_stale(tripinfo_path: str) -> None:
    for suffix in ("", ".stats.xml", ".meta.json"):
        try:
            os.remove(tripinfo_path + suffix)
        except FileNotFoundError:
            pass


def _check_api(params: GlosaParams) -> None:
    try:
        r = requests.get(f"{params.api_url}/health", timeout=3.0)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(
            f"C# API'ye ulaşılamıyor ({params.api_url}). GLOSA koşusu sessizce "
            f"baseline'a dönmesin diye durduruldu: {exc}"
        ) from exc


def run_episode(
    seed: int,
    glosa_enabled: bool,
    tripinfo_path: str,
    scale: float = 1.2,
    penetration: float = 0.20,
    params: GlosaParams | None = None,
    gui: bool = False,
    max_sim_time: float = 7200.0,
) -> dict:
    """Koşuyu bitirir, tripinfo ve <tripinfo>.meta.json yazar, meta sözlüğünü döndürür."""
    params = params or GlosaParams()
    extras: dict = {}
    if params.min_eco_kmh is not None:
        extras["minEcoSpeedMps"] = round(params.min_eco_kmh / 3.6, 3)
    if params.safety_buffer_sec is not None:
        extras["safetyBufferSec"] = params.safety_buffer_sec
    if params.max_lane_veh is not None:
        extras["maxLaneVehCount"] = params.max_lane_veh
    binary, _ = find_sumo(gui)
    import traci  # find_sumo yolu eklediği için burada import ediliyor

    if glosa_enabled:
        _check_api(params)

    tripinfo_path = os.path.abspath(tripinfo_path)
    os.makedirs(os.path.dirname(tripinfo_path), exist_ok=True)
    _remove_stale(tripinfo_path)  # yarım kalmış önceki koşunun artıkları

    cmd = [
        binary, "-c", SUMO_CFG,
        "--scale", str(scale),
        "--seed", str(seed),
        "--step-length", "1.0",
        "--no-warnings", "true",
        "--no-step-log", "true",
        "--tripinfo-output", tripinfo_path,
        "--statistic-output", tripinfo_path + ".stats.xml",
        "--device.emissions.probability", "1",
    ]
    if gui:
        cmd += ["--start", "--quit-on-end"]

    meta = {
        "seed": seed, "glosa_enabled": glosa_enabled, "scale": scale,
        "penetration": penetration, "params": asdict(params),
        "actions": Counter(), "api_calls": 0, "api_errors": 0,
        "requests": 0, "advised_vehicles": 0, "end_time": None,
    }
    advised: set[str] = set()
    equipped_cache: dict[str, bool] = {}

    def equipped(vid: str) -> bool:
        if vid not in equipped_cache:
            equipped_cache[vid] = is_equipped(seed, vid, penetration)
        return equipped_cache[vid]

    traci.start(cmd)
    try:
        tls_lanes: dict[str, dict[str, list[int]]] = {}
        for tls_id in traci.trafficlight.getIDList():
            lane_map: dict[str, list[int]] = {}
            for idx, lg in enumerate(traci.trafficlight.getControlledLinks(tls_id)):
                if lg:
                    lane_map.setdefault(lg[0][0], []).append(idx)
            tls_lanes[tls_id] = lane_map

        last_phase = {t: -1 for t in tls_lanes}
        phase_elapsed = {t: 0 for t in tls_lanes}

        while (
            traci.simulation.getMinExpectedNumber() > 0
            and traci.simulation.getTime() < max_sim_time
        ):
            traci.simulationStep()
            if not glosa_enabled:
                continue  # baseline: saf simülasyon

            pressure: dict[str, tuple[int, int, int]] = {}
            for tls_id, lanes in tls_lanes.items():
                cur = traci.trafficlight.getPhase(tls_id)
                if cur == last_phase[tls_id]:
                    phase_elapsed[tls_id] += 1
                else:
                    last_phase[tls_id] = cur
                    phase_elapsed[tls_id] = 1
                tv = th = 0
                for lid in lanes:
                    tv += traci.lane.getLastStepVehicleNumber(lid)
                    th += traci.lane.getLastStepHaltingNumber(lid)
                pressure[tls_id] = (tv, th, cur)

            # 1. geçiş: her şeridin kavşağa en yakın aracı (donanımlı olsun olmasın)
            info, leaders = {}, {}
            for vid in traci.vehicle.getIDList():
                nxt = traci.vehicle.getNextTLS(vid)
                lane_id = traci.vehicle.getLaneID(vid)
                info[vid] = (lane_id, nxt)
                if nxt:
                    dist = nxt[0][2]
                    if lane_id not in leaders or dist < leaders[lane_id][0]:
                        leaders[lane_id] = (dist, vid)

            # 2. geçiş: yalnızca donanımlı ve şerit lideri araçlar için istek
            requests_batch = []
            for vid, (lane_id, nxt) in info.items():
                if not equipped(vid):
                    continue
                is_leader = lane_id in leaders and leaders[lane_id][1] == vid
                if nxt and is_leader:
                    tls_id, _, dist, state_char = nxt[0]
                    if dist <= params.activation_dist and tls_id in pressure:
                        tv, th, cur = pressure[tls_id]
                        lv = traci.lane.getLastStepVehicleNumber(lane_id)
                        lh = traci.lane.getLastStepHaltingNumber(lane_id)
                        requests_batch.append({
                            "vehicleId": vid,
                            "tlsId": tls_id,
                            "laneId": lane_id,
                            "distanceToJunctionMeters": round(dist, 2),
                            "currentSpeedMps": round(traci.vehicle.getSpeed(vid), 2),
                            "maxAllowedSpeedMps": round(traci.lane.getMaxSpeed(lane_id), 2),
                            "currentPhase": cur,
                            "phaseElapsedSec": phase_elapsed[tls_id],
                            "laneVehCount": lv,
                            "laneHaltingCount": lh,
                            "laneMeanSpeed": round(traci.lane.getLastStepMeanSpeed(lane_id), 2),
                            "laneOccupancy": round(traci.lane.getLastStepOccupancy(lane_id), 2),
                            "competingVehCount": max(0, tv - lv),
                            "competingHaltingCount": max(0, th - lh),
                            "isCurrentlyGreen": state_char in ("G", "g"),
                            **extras,
                        })
                        continue
                traci.vehicle.setSpeed(vid, -1)

            if not requests_batch:
                continue

            meta["api_calls"] += 1
            meta["requests"] += len(requests_batch)
            try:
                resp = requests.post(
                    f"{params.api_url}/glosa/advise-batch",
                    json=requests_batch, timeout=params.api_timeout,
                )
                resp.raise_for_status()
                for item in resp.json():
                    vid, action = item["vehicleId"], item["advisoryAction"]
                    meta["actions"][action] += 1
                    advised.add(vid)
                    if action in params.apply_actions:
                        traci.vehicle.slowDown(
                            vid, item["recommendedSpeedMps"], params.slowdown_sec
                        )
                    else:
                        traci.vehicle.setSpeed(vid, -1)
            except requests.RequestException:
                meta["api_errors"] += 1

        meta["end_time"] = traci.simulation.getTime()
    finally:
        traci.close()

    meta["advised_vehicles"] = len(advised)
    meta["actions"] = dict(meta["actions"])
    with open(tripinfo_path + ".meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    return meta
