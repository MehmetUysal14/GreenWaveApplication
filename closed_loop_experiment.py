import os
import sys
import shutil
import requests

possible_sumo_homes = [
    os.environ.get("SUMO_HOME", ""),
    r"C:\Program Files\Eclipse\Sumo",
    r"C:\Program Files (x86)\Eclipse\Sumo",
    r"C:\Program Files (x86)\SUMO",
    r"C:\Program Files\SUMO"
]

SUMO_BIN = shutil.which("sumo-gui")  # Görsel takip için sumo-gui (hızlı deney için 'sumo' yapabilirsiniz)
SUMO_HOME_DIR = None
for path in possible_sumo_homes:
    if path and os.path.exists(os.path.join(path, "bin", "sumo-gui.exe")):
        SUMO_HOME_DIR = path
        if not SUMO_BIN:
            SUMO_BIN = os.path.join(path, "bin", "sumo-gui.exe")
        break

os.environ["SUMO_HOME"] = SUMO_HOME_DIR
sys.path.append(os.path.join(SUMO_HOME_DIR, "tools"))

import traci

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SUMO_CFG = os.path.join(SCRIPT_DIR, "osm.sumocfg")
API_BASE_URL = "http://localhost:5050/api"

GLOSA_ACTIVATION_DIST = 150.0  # Kavşağa 250m kala GLOSA devreye girer
TEST_SEED = 999
TEST_SCALE = 1.2
MAX_STEPS = 1200  # 20 dakikalık karşılaştırmalı deney

def run_experiment(glosa_enabled: bool):
    mode_name = "GLOSA AKTİF" if glosa_enabled else "BASELINE (GLOSA KAPALI)"
    print(f"\n--- Deney Başlıyor: {mode_name} ---")

    sumo_cmd = [
        SUMO_BIN, "-c", SUMO_CFG,
        "--scale", str(TEST_SCALE),
        "--seed", str(TEST_SEED),
        "--start", "--quit-on-end",
        "--no-warnings", "true"
    ]
    traci.start(sumo_cmd)

    # TLS koordinatlarını ve kontrol ettiği şeritleri hazırla
    tls_coords = {}
    tls_lanes = {}
    for tls_id in traci.trafficlight.getIDList():
        links = traci.trafficlight.getControlledLinks(tls_id)
        lane_map = {}
        first_lane = None
        for idx, lg in enumerate(links):
            if lg:
                in_lane = lg[0][0]
                if first_lane is None:
                    first_lane = in_lane
                lane_map.setdefault(in_lane, []).append(idx)
        tls_lanes[tls_id] = lane_map

        # Junction ID yerine ışığın bağlı olduğu şeridin kavşak ucundaki (son) koordinatını al
        if first_lane:
            shape = traci.lane.getShape(first_lane)
            j_x, j_y = shape[-1]
            lon, lat = traci.simulation.convertGeo(j_x, j_y)
            tls_coords[tls_id] = (lat, lon)
        else:
            tls_coords[tls_id] = (37.8715, 32.4846)

        links = traci.trafficlight.getControlledLinks(tls_id)
        lane_map = {}
        for idx, lg in enumerate(links):
            if lg:
                lane_map.setdefault(lg[0][0], []).append(idx)
        tls_lanes[tls_id] = lane_map

    last_phase = {tls: -1 for tls in tls_lanes}
    phase_elapsed = {tls: 0 for tls in tls_lanes}

    total_waiting_time = 0.0
    total_fuel_ml = 0.0
    step = 0

    while traci.simulation.getMinExpectedNumber() > 0 and step < MAX_STEPS:
        traci.simulationStep()
        sim_time = traci.simulation.getTime()

        # 1. Faz sürelerini ve kavşak baskılarını güncelle
        tls_snapshots = []
        junction_pressure = {}
        for tls_id, lanes in tls_lanes.items():
            cur_phase = traci.trafficlight.getPhase(tls_id)
            ryg = traci.trafficlight.getRedYellowGreenState(tls_id)
            if cur_phase == last_phase[tls_id]:
                phase_elapsed[tls_id] += 1
            else:
                last_phase[tls_id] = cur_phase
                phase_elapsed[tls_id] = 1

            tot_v, tot_h = 0, 0
            for l_id in lanes:
                tot_v += traci.lane.getLastStepVehicleNumber(l_id)
                tot_h += traci.lane.getLastStepHaltingNumber(l_id)
            junction_pressure[tls_id] = (tot_v, tot_h, cur_phase, ryg)

            lat, lon = tls_coords[tls_id]
            tls_snapshots.append({
                "tlsId": tls_id, "lat": lat, "lon": lon,
                "currentPhase": cur_phase, "rygState": ryg
            })

        # 2. Araçları tara, GLOSA kapsamındakileri C# API batch listesine ekle
        # 2. Araçları tara, her şeritteki en öndeki (lider) aracı bul
        active_vehicles = traci.vehicle.getIDList()
        glosa_requests = []
        veh_meta = {}
        lane_leaders = {}  # {lane_id: (en_kucuk_dist, veh_id)}

        for veh_id in active_vehicles:
            speed = traci.vehicle.getSpeed(veh_id)
            wait = traci.vehicle.getWaitingTime(veh_id)
            fuel = traci.vehicle.getFuelConsumption(veh_id)
            total_waiting_time += wait
            total_fuel_ml += fuel

            x, y = traci.vehicle.getPosition(veh_id)
            lon, lat = traci.simulation.convertGeo(x, y)
            
            next_tls_list = traci.vehicle.getNextTLS(veh_id)
            lane_id = traci.vehicle.getLaneID(veh_id)
            
            veh_meta[veh_id] = {
                "lat": lat, "lon": lon, "speed": speed,
                "lane_id": lane_id, "next_tls": next_tls_list
            }

            if next_tls_list:
                tls_id, tls_link_idx, dist, state_char = next_tls_list[0]
                if dist <= GLOSA_ACTIVATION_DIST:
                    # Bu şeritte kavşağa daha yakın başka bir araç yoksa lider olarak kaydet
                    if lane_id not in lane_leaders or dist < lane_leaders[lane_id][0]:
                        lane_leaders[lane_id] = (dist, veh_id)

        # Sadece şeridin lider aracını (veya önü açık araçları) GLOSA API'ye gönder
        for veh_id, meta in veh_meta.items():
            next_tls_list = meta["next_tls"]
            lane_id = meta["lane_id"]
            is_lane_leader = (lane_id in lane_leaders and lane_leaders[lane_id][1] == veh_id)

            if next_tls_list and is_lane_leader:
                tls_id, tls_link_idx, dist, state_char = next_tls_list[0]
                if dist <= GLOSA_ACTIVATION_DIST and tls_id in junction_pressure:
                    tot_v, tot_h, cur_phase, ryg = junction_pressure[tls_id]
                    l_veh = traci.lane.getLastStepVehicleNumber(lane_id)
                    l_halt = traci.lane.getLastStepHaltingNumber(lane_id)
                    l_speed = traci.lane.getLastStepMeanSpeed(lane_id)
                    l_occ = traci.lane.getLastStepOccupancy(lane_id)
                    max_speed = traci.lane.getMaxSpeed(lane_id)

                    glosa_requests.append({
                        "vehicleId": veh_id,
                        "tlsId": tls_id,
                        "laneId": lane_id,
                        "distanceToJunctionMeters": round(dist, 2),
                        "currentSpeedMps": round(meta["speed"], 2),
                        "maxAllowedSpeedMps": round(max_speed, 2),
                        "currentPhase": cur_phase,
                        "phaseElapsedSec": phase_elapsed[tls_id],
                        "laneVehCount": l_veh,
                        "laneHaltingCount": l_halt,
                        "laneMeanSpeed": round(l_speed, 2),
                        "laneOccupancy": round(l_occ, 2),
                        "competingVehCount": max(0, tot_v - l_veh),
                        "competingHaltingCount": max(0, tot_h - l_halt),
                        "isCurrentlyGreen": state_char in ('G', 'g')
                    })
            elif glosa_enabled:
                # Lider olmayan takipçi araçlar kendi güvenli takip mesafesiyle ilerlesin
                traci.vehicle.setSpeed(veh_id, -1)

        # 3. C# ONNX API'den toplu hız önerisi al ve GLOSA aktifse araca uygula
        advisories = {}
        if glosa_requests:
            try:
                resp = requests.post(f"{API_BASE_URL}/glosa/advise-batch", json=glosa_requests, timeout=1.0)
                if resp.status_code == 200:
                    for item in resp.json():
                        advisories[item["vehicleId"]] = item
                        if glosa_enabled:
                            action = item["advisoryAction"]
                            # closed_loop_experiment.py içinde setSpeed yerine yumuşak geçiş:
                            if action in ("DECELERATE_GLIDE", "MAINTAIN", "CRUISE_GREEN"):
                                # Hedef hıza 3 saniyelik yumuşak ivme profiliyle geçiş yap (yakıt tasarrufu sağlar)
                                traci.vehicle.slowDown(item["vehicleId"], item["recommendedSpeedMps"], 1.5)
                            else:
                                traci.vehicle.setSpeed(item["vehicleId"], -1)
            except requests.RequestException:
                pass

        # 4. Canlı harita ön yüzü için State Provider'ı güncelle
        veh_snapshots = []
        for veh_id, meta in veh_meta.items():
            adv = advisories.get(veh_id)
            veh_snapshots.append({
                "vehicleId": veh_id,
                "lat": meta["lat"],
                "lon": meta["lon"],
                "currentSpeedKmh": round(meta["speed"] * 3.6, 1),
                "recommendedSpeedKmh": adv["recommendedSpeedKmh"] if adv else None,
                "advisoryAction": adv["advisoryAction"] if adv else None,
                "targetTlsId": adv["tlsId"] if adv else None,
                "predictedTtgSec": adv["predictedTimeToGreenSec"] if adv else None
            })

        try:
            requests.post(f"{API_BASE_URL}/simulation/state", json={
                "simTime": sim_time,
                "glosaEnabled": glosa_enabled,
                "vehicles": veh_snapshots,
                "trafficLights": tls_snapshots,
                "updatedAtUtc": "2026-12-16T00:00:00Z"
            }, timeout=0.5)
        except requests.RequestException:
            pass

        step += 1

    traci.close()
    print(f"Sonuç [{mode_name}] -> Toplam Bekleme Süresi: {total_waiting_time:.1f} sn | Toplam Yakıt: {total_fuel_ml / 740000.0:.2f} Litre")
    return total_waiting_time, total_fuel_ml / 740000.0

if __name__ == "__main__":
    base_wait, base_fuel = run_experiment(glosa_enabled=False)
    glosa_wait, glosa_fuel = run_experiment(glosa_enabled=True)

    wait_diff = ((base_wait - glosa_wait) / base_wait * 100) if base_wait > 0 else 0
    fuel_diff = ((base_fuel - glosa_fuel) / base_fuel * 100) if base_fuel > 0 else 0

    print("\n================ KAPALI DÖNGÜ DENEY ÖZETİ ================")
    print(f"Bekleme Süresi Değişimi : %{wait_diff:+.2f} ({base_wait:.1f}s -> {glosa_wait:.1f}s)")
    print(f"Yakıt Tüketimi Değişimi : %{fuel_diff:+.2f} ({base_fuel:.2f}L -> {glosa_fuel:.2f}L)")