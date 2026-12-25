import os
import sys
import shutil
import csv

# 1. Olası SUMO kurulum dizinlerini otomatik kontrol et
possible_sumo_homes = [
    os.environ.get("SUMO_HOME", ""),
    r"C:\Program Files\Eclipse\Sumo",
    r"C:\Program Files (x86)\Eclipse\Sumo",
    r"C:\Program Files (x86)\SUMO",
    r"C:\Program Files\SUMO"
]

SUMO_BIN = shutil.which("sumo")  # Önce sistem PATH'inde ara
SUMO_HOME_DIR = None

for path in possible_sumo_homes:
    if path and os.path.exists(os.path.join(path, "bin", "sumo.exe")):
        SUMO_HOME_DIR = path
        if not SUMO_BIN:
            SUMO_BIN = os.path.join(path, "bin", "sumo.exe")
        break

if not SUMO_BIN or not SUMO_HOME_DIR:
    sys.exit("HATA: sumo.exe bulunamadı! Lütfen SUMO kurulum yolunu kontrol edin.")

# Güncel SUMO tools yolunu ekle
os.environ["SUMO_HOME"] = SUMO_HOME_DIR
sys.path.append(os.path.join(SUMO_HOME_DIR, "tools"))

import traci

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SUMO_CFG = os.path.join(SCRIPT_DIR, "osm.sumocfg")
OUTPUT_CSV = os.path.join(SCRIPT_DIR, "actuated_spat_dataset.csv")

TRAFFIC_SCALES = [0.6, 1.0, 1.4, 1.8]
SEEDS = [42, 101, 202, 303, 404]
MAX_STEPS = 3600

def get_controlled_lanes_mapping():
    tls_map = {}
    for tls_id in traci.trafficlight.getIDList():
        links = traci.trafficlight.getControlledLinks(tls_id)
        lane_indices = {}
        for idx, link_group in enumerate(links):
            if link_group:
                in_lane = link_group[0][0]
                if in_lane not in lane_indices:
                    lane_indices[in_lane] = []
                lane_indices[in_lane].append(idx)
        tls_map[tls_id] = lane_indices
    return tls_map

def clean_incomplete_last_run(csv_path, last_completed_run):
    """Yarıda kesilen koşuya ait satırları temizler, tamamlanmış koşuları korur."""
    if not os.path.exists(csv_path):
        return
    temp_path = csv_path + ".tmp"
    kept_rows = 0
    with open(csv_path, mode="r", encoding="utf-8", newline="") as infile, \
         open(temp_path, mode="w", encoding="utf-8", newline="") as outfile:
        reader = csv.reader(infile)
        writer = csv.writer(outfile)
        header = next(reader, None)
        if header:
            writer.writerow(header)
        for row in reader:
            if row and int(row[0]) <= last_completed_run:
                writer.writerow(row)
                kept_rows += 1
    os.replace(temp_path, csv_path)
    print(f"Temizlik tamamlandı: Run 1..{last_completed_run} korundu ({kept_rows} satır).")

def run_simulation(run_id, scale, seed, writer):
    sumo_cmd = [
        SUMO_BIN,
        "-c", SUMO_CFG,
        "--scale", str(scale),
        "--seed", str(seed),
        "--no-warnings", "true",
        "--step-length", "1.0"
    ]
    
    traci.start(sumo_cmd)
    tls_map = get_controlled_lanes_mapping()
    
    last_phase = {tls: -1 for tls in tls_map}
    phase_elapsed = {tls: 0 for tls in tls_map}

    step = 0
    while traci.simulation.getMinExpectedNumber() > 0 and step < MAX_STEPS:
        traci.simulationStep()
        sim_time = traci.simulation.getTime()

        for tls_id, lanes in tls_map.items():
            if traci.trafficlight.getProgram(tls_id) == "off":
                continue

            current_phase = traci.trafficlight.getPhase(tls_id)
            ryg_state = traci.trafficlight.getRedYellowGreenState(tls_id)
            
            if current_phase == last_phase[tls_id]:
                phase_elapsed[tls_id] += 1
            else:
                last_phase[tls_id] = current_phase
                phase_elapsed[tls_id] = 1

            total_junction_veh = 0
            total_junction_halting = 0
            lane_stats = {}

            for lane_id in lanes.keys():
                veh_num = traci.lane.getLastStepVehicleNumber(lane_id)
                halt_num = traci.lane.getLastStepHaltingNumber(lane_id)
                mean_speed = traci.lane.getLastStepMeanSpeed(lane_id)
                occupancy = traci.lane.getLastStepOccupancy(lane_id)
                
                lane_stats[lane_id] = (veh_num, halt_num, mean_speed, occupancy)
                total_junction_veh += veh_num
                total_junction_halting += halt_num

            for lane_id, indices in lanes.items():
                veh_num, halt_num, mean_speed, occupancy = lane_stats[lane_id]
                states_for_lane = [ryg_state[i] for i in indices if i < len(ryg_state)]
                is_green = 1 if any(s in ('G', 'g') for s in states_for_lane) else 0
                
                other_lanes_halting = total_junction_halting - halt_num
                other_lanes_veh = total_junction_veh - veh_num

                writer.writerow([
                    run_id, scale, seed, int(sim_time), tls_id, lane_id,
                    current_phase, phase_elapsed[tls_id],
                    veh_num, halt_num, round(mean_speed, 2), round(occupancy, 2),
                    other_lanes_veh, other_lanes_halting,
                    is_green
                ])
        step += 1

    traci.close()
    print(f"Tamamlandı -> Run: {run_id} | Scale: {scale} | Seed: {seed} | Süre: {step}s")

def main():
    # Son eksiksiz biten koşu numarası (Terminal çıktınızda Run: 7 tamamlanmıştı)
    LAST_COMPLETED_RUN = 7

    if os.path.exists(OUTPUT_CSV) and LAST_COMPLETED_RUN > 0:
        clean_incomplete_last_run(OUTPUT_CSV, LAST_COMPLETED_RUN)
        file_mode = "a"
        write_header = False
    else:
        file_mode = "w"
        write_header = True

    headers = [
        "run_id", "traffic_scale", "seed", "sim_time", "tls_id", "lane_id",
        "current_phase", "phase_elapsed_sec",
        "lane_veh_count", "lane_halting_count", "lane_mean_speed", "lane_occupancy",
        "competing_veh_count", "competing_halting_count",
        "is_green"
    ]

    with open(OUTPUT_CSV, mode=file_mode, newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if write_header:
            writer.writerow(headers)
        
        run_counter = 1
        for scale in TRAFFIC_SCALES:
            for seed in SEEDS:
                if run_counter <= LAST_COMPLETED_RUN:
                    run_counter += 1
                    continue
                run_simulation(run_counter, scale, seed, writer)
                run_counter += 1

if __name__ == "__main__":
    main()