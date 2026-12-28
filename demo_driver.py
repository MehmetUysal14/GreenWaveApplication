from __future__ import annotations

import argparse
import csv
import json
import os
import time

import requests

from metrics import load_tripinfo
from run_episode import SUMO_CFG, GlosaParams
from sumo_env import find_sumo


def edge_of(lane_id: str) -> str:
    return lane_id.rsplit("_", 1)[0]


def pick_user_vehicle(tc, departed_ids, controlled_edges: set[str], min_lights: int,
                      min_route_m: float = 0.0):
    for vid in departed_ids:
        route = tc.vehicle.getRoute(vid)
        if sum(1 for e in route if e in controlled_edges) < min_lights:
            continue
        if min_route_m > 0 and sum(tc.lane.getLength(e + "_0") for e in route) < min_route_m:
            continue
        return vid
    return None


def is_lane_leader(tc, user: str, lane_id: str, user_dist: float) -> bool:
    for vid in tc.lane.getLastStepVehicleIDs(lane_id):
        if vid == user:
            continue
        nxt = tc.vehicle.getNextTLS(vid)
        if nxt and nxt[0][2] < user_dist:
            return False
    return True


def vehicle_dto(vid, lat, lon, speed_kmh, advice=None, dist=None, light=None) -> dict:
    d = {
        "vehicleId": vid, "lat": round(lat, 6), "lon": round(lon, 6),
        "currentSpeedKmh": round(speed_kmh, 1),
        "recommendedSpeedKmh": None, "advisoryAction": None,
        "targetTlsId": None, "predictedTtgSec": None,
    }
    if advice:
        d.update({
            "recommendedSpeedKmh": advice["recommendedSpeedKmh"],
            "advisoryAction": advice["advisoryAction"],
            "targetTlsId": advice["tlsId"],
            "predictedTtgSec": round(advice["predictedTimeToGreenSec"], 1),
        })
    if dist is not None:
        d["distanceToTlsM"] = round(dist, 1)
        d["targetLightState"] = light
    return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=2001)
    ap.add_argument("--scale", type=float, default=1.2)
    ap.add_argument("--vehicle", default=None, help="takip edilecek araç kimliği (yoksa otomatik seçilir)")
    ap.add_argument("--min-lights", type=int, default=4, help="otomatik seçimde rotadaki asgari ışıklı kenar sayısı")
    ap.add_argument("--min-route-m", type=float, default=2500.0, help="otomatik seçimde asgari rota uzunluğu (m)")
    ap.add_argument("--min-depart", type=float, default=120.0, help="otomatik seçim bu saniyeden sonra")
    ap.add_argument("--no-accel", action="store_true", help="hızlanma önerme (düzeltilmiş politika)")
    ap.add_argument("--no-wait", action="store_true", help="araç yola çıkınca tarayıcıyı beklemeden devam et")
    ap.add_argument("--no-glosa", action="store_true", help="baseline: araç öneri almaz/uygulamaz")
    ap.add_argument("--no-push", action="store_true", help="durumu API'ye itme (yalnızca iz/özet)")
    ap.add_argument("--any-position", action="store_true", help="lider olmasa da öneri iste (değerlendirilmemiş mod)")
    ap.add_argument("--delay", type=float, default=0.5,
                    help="takip edilen araç yoldayken adım başına bekleme (sn); 1.0 = gerçek zaman, 0 = en hızlı")
    ap.add_argument("--radius", type=float, default=500.0, help="kullanıcı çevresinde gösterilecek araç yarıçapı (m)")
    ap.add_argument("--activation-dist", type=float, default=250.0)
    ap.add_argument("--min-eco-kmh", type=float, default=25.0)
    ap.add_argument("--slowdown-sec", type=float, default=0.5)
    ap.add_argument("--api-url", default=GlosaParams.api_url)
    ap.add_argument("--out-dir", default="results_demo")
    ap.add_argument("--gui", action="store_true")
    ap.add_argument("--max-sim-time", type=float, default=7200.0)
    args = ap.parse_args()

    glosa = not args.no_glosa
    params = GlosaParams(
        activation_dist=args.activation_dist, min_eco_kmh=args.min_eco_kmh,
        slowdown_sec=args.slowdown_sec, apply_actions=("DECELERATE_GLIDE",), api_url=args.api_url,
    )
    extras = {"minEcoSpeedMps": round(params.min_eco_kmh / 3.6, 3)}
    if args.no_accel:
        extras["allowAcceleration"] = False

    push = not args.no_push
    api_ok = True
    try:
        requests.get(f"{params.api_url}/health", timeout=3.0).raise_for_status()
    except requests.RequestException as exc:
        api_ok = False
        if glosa:
            raise SystemExit(f"GLOSA modu için C# API gerekli ({params.api_url}): {exc}")
        print(f"UYARI: API'ye ulaşılamıyor, durum itilmeyecek ({exc})")
    push = push and api_ok

    binary, _ = find_sumo(args.gui)
    import traci

    os.makedirs(args.out_dir, exist_ok=True)
    mode = "glosa" if glosa else "baseline"
    tripinfo = os.path.abspath(os.path.join(args.out_dir, f"seed{args.seed}_{mode}_tripinfo.xml"))
    cmd = [
        binary, "-c", SUMO_CFG, "--scale", str(args.scale), "--seed", str(args.seed),
        "--step-length", "1.0", "--no-warnings", "true", "--no-step-log", "true",
        "--tripinfo-output", tripinfo, "--statistic-output", tripinfo + ".stats.xml",
        "--device.emissions.probability", "1",
    ]
    if args.gui:
        cmd += ["--start", "--quit-on-end"]

    user = args.vehicle
    waited = False
    trace: list[dict] = []
    counters = {"requests": 0, "api_errors": 0, "applied_steps": 0, "push_errors": 0}
    actions: dict[str, int] = {}

    traci.start(cmd)
    try:
        tls_lanes: dict[str, dict[str, list[int]]] = {}
        tls_geo: dict[str, tuple[float, float]] = {}
        controlled_edges: set[str] = set()
        for tls_id in traci.trafficlight.getIDList():
            lane_map: dict[str, list[int]] = {}
            for idx, lg in enumerate(traci.trafficlight.getControlledLinks(tls_id)):
                if lg:
                    lane_map.setdefault(lg[0][0], []).append(idx)
            tls_lanes[tls_id] = lane_map
            controlled_edges.update(edge_of(l) for l in lane_map)
            x, y = traci.lane.getShape(next(iter(lane_map)))[-1]
            lon, lat = traci.simulation.convertGeo(x, y)
            tls_geo[tls_id] = (lat, lon)
        last_phase = {t: -1 for t in tls_lanes}
        phase_elapsed = {t: 0 for t in tls_lanes}

        sample_ids: list[str] = []
        if user:
            print(f"Takip edilen araç: {user}")
            if push:
                print(f"Sayfa bağlantısı: http://localhost:5050/driver.html#veh={user}")
        else:
            print("Araç otomatik seçilecek (rotasında yeterli ışık olan ilk araç)...")

        while traci.simulation.getMinExpectedNumber() > 0 and traci.simulation.getTime() < args.max_sim_time:
            traci.simulationStep()
            t = traci.simulation.getTime()
            if len(sample_ids) < 5:
                sample_ids += [v for v in traci.simulation.getDepartedIDList() if v not in sample_ids][: 5 - len(sample_ids)]

            if user is None and t >= args.min_depart:
                user = pick_user_vehicle(traci, traci.simulation.getDepartedIDList(),
                                         controlled_edges, args.min_lights, args.min_route_m)
                if user:
                    print(f"Seçilen araç: {user}  (t={t:.0f} sn)")
                    print(f"Tarayıcıda aç: http://localhost:5050/driver.html#veh={user}")
                    print(f"Aynı araçla baseline için: python demo_driver.py --seed {args.seed} "
                          f"--vehicle {user} --no-glosa --no-push --delay 0")

            pressure = {}
            for tls_id, lanes in tls_lanes.items():
                cur = traci.trafficlight.getPhase(tls_id)
                if cur == last_phase[tls_id]:
                    phase_elapsed[tls_id] += 1
                else:
                    last_phase[tls_id], phase_elapsed[tls_id] = cur, 1
                tv = th = 0
                for lid in lanes:
                    tv += traci.lane.getLastStepVehicleNumber(lid)
                    th += traci.lane.getLastStepHaltingNumber(lid)
                pressure[tls_id] = (tv, th, cur)

            advice = dist = light = None
            user_speed = 0.0
            active = set(traci.vehicle.getIDList())
            user_active = bool(user) and user in active
            if user_active and not waited:
                waited = True
                if push and not args.no_wait:
                    print(f"\nAraç {user} yola çıktı. Sayfayı aç: http://localhost:5050/driver.html#veh={user}")
                    input("Hazır olunca Enter'a bas, simülasyon başlasın... ")
            if user and user in traci.simulation.getArrivedIDList():
                break
            if user and user in active:
                lane_id = traci.vehicle.getLaneID(user)
                nxt = traci.vehicle.getNextTLS(user)
                user_speed = traci.vehicle.getSpeed(user)
                applied = 0
                if nxt:
                    tls_id, _, dist, light = nxt[0]
                    eligible = (dist <= params.activation_dist and tls_id in pressure
                                and (args.any_position or is_lane_leader(traci, user, lane_id, dist)))
                    if glosa and eligible:
                        tv, th, cur = pressure[tls_id]
                        lv = traci.lane.getLastStepVehicleNumber(lane_id)
                        lh = traci.lane.getLastStepHaltingNumber(lane_id)
                        req = {
                            "vehicleId": user, "tlsId": tls_id, "laneId": lane_id,
                            "distanceToJunctionMeters": round(dist, 2),
                            "currentSpeedMps": round(user_speed, 2),
                            "maxAllowedSpeedMps": round(traci.lane.getMaxSpeed(lane_id), 2),
                            "currentPhase": cur, "phaseElapsedSec": phase_elapsed[tls_id],
                            "laneVehCount": lv, "laneHaltingCount": lh,
                            "laneMeanSpeed": round(traci.lane.getLastStepMeanSpeed(lane_id), 2),
                            "laneOccupancy": round(traci.lane.getLastStepOccupancy(lane_id), 2),
                            "competingVehCount": max(0, tv - lv),
                            "competingHaltingCount": max(0, th - lh),
                            "isCurrentlyGreen": light in ("G", "g"), **extras,
                        }
                        counters["requests"] += 1
                        try:
                            r = requests.post(f"{params.api_url}/glosa/advise-batch", json=[req],
                                              timeout=params.api_timeout)
                            r.raise_for_status()
                            advice = r.json()[0]
                            actions[advice["advisoryAction"]] = actions.get(advice["advisoryAction"], 0) + 1
                            if advice["advisoryAction"] in params.apply_actions:
                                traci.vehicle.slowDown(user, advice["recommendedSpeedMps"], params.slowdown_sec)
                                applied = 1
                                counters["applied_steps"] += 1
                            else:
                                traci.vehicle.setSpeed(user, -1)
                        except requests.RequestException:
                            counters["api_errors"] += 1
                    elif glosa:
                        traci.vehicle.setSpeed(user, -1)
                trace.append({
                    "t": t, "speed_kmh": round(user_speed * 3.6, 2), "dist_to_tls_m": None if dist is None else round(dist, 1),
                    "light": light or "", "action": advice["advisoryAction"] if advice else "",
                    "recommended_kmh": advice["recommendedSpeedKmh"] if advice else "",
                    "pred_ttg_s": round(advice["predictedTimeToGreenSec"], 1) if advice else "",
                    "applied": applied, "waiting_s": traci.vehicle.getWaitingTime(user), "lane": lane_id,
                })

            if push and (user_active or int(t) % 10 == 0):
                ux = uy = None
                if user and user in active:
                    ux, uy = traci.vehicle.getPosition(user)
                vlist = []
                for vid in active:
                    x, y = traci.vehicle.getPosition(vid)
                    if ux is not None and vid != user and ((x - ux) ** 2 + (y - uy) ** 2) ** 0.5 > args.radius:
                        continue
                    lon, lat = traci.simulation.convertGeo(x, y)
                    if vid == user:
                        vlist.append(vehicle_dto(vid, lat, lon, user_speed * 3.6, advice, dist, light))
                    else:
                        vlist.append(vehicle_dto(vid, lat, lon, traci.vehicle.getSpeed(vid) * 3.6))
                tls_list = [{"tlsId": tid, "lat": tls_geo[tid][0], "lon": tls_geo[tid][1],
                             "currentPhase": pressure[tid][2],
                             "rygState": traci.trafficlight.getRedYellowGreenState(tid)} for tid in tls_lanes]
                try:
                    requests.post(f"{params.api_url}/simulation/state", timeout=1.0, json={
                        "simTime": t, "glosaEnabled": glosa, "vehicles": vlist, "trafficLights": tls_list,
                        "updatedAtUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    })
                except requests.RequestException:
                    counters["push_errors"] += 1
                if user_active and args.delay > 0:
                    time.sleep(args.delay)
    finally:
        traci.close()

    if args.vehicle and not waited:
        raise SystemExit(f"Araç '{args.vehicle}' simülasyonda hiç görülmedi. Kimliği tam yazın "
                         f"(örn. araç kimlikleri şu biçimde: {', '.join(sample_ids)}).")
    if not user:
        raise SystemExit("Uygun araç bulunamadı (--min-lights değerini düşürün veya --vehicle verin).")

    base = os.path.join(args.out_dir, f"seed{args.seed}_{mode}_veh{user}")
    if trace:
        with open(base + "_trace.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(trace[0].keys()))
            w.writeheader()
            w.writerows(trace)

    summary = {"seed": args.seed, "vehicle": user, "mode": mode, "scale": args.scale,
               "counters": counters, "actions": actions, "trace_steps": len(trace)}
    try:
        df = load_tripinfo(tripinfo)
        row = df[df["id"] == user]
        if not row.empty:
            summary["trip"] = {k: float(row.iloc[0][k]) for k in
                               ("duration", "waiting_time", "time_loss", "stops", "fuel_l")}
    except (ValueError, FileNotFoundError):
        pass
    with open(base + "_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    print(f"\n=== Özet ({mode}, araç {user}, seed {args.seed}) ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"İz: {base}_trace.csv")


if __name__ == "__main__":
    main()
