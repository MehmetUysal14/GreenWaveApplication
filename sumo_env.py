"""SUMO kurulumunu bulur ve `import traci` için yolu hazırlar.

Önceden collect_data.py, closed_loop_experiment.py ve multi_seed_glosa_eval.py
içinde kopyalanmış olan kurulum arama kodunun tek yerde toplanmış hali.
"""
from __future__ import annotations

import os
import shutil
import sys

_CANDIDATE_HOMES = [
    os.environ.get("SUMO_HOME", ""),
    r"C:\Program Files\Eclipse\Sumo",
    r"C:\Program Files (x86)\Eclipse\Sumo",
    r"C:\Program Files (x86)\SUMO",
    r"C:\Program Files\SUMO",
    "/usr/share/sumo",
    "/opt/sumo",
]


def find_sumo(gui: bool = False) -> tuple[str, str]:
    """(çalıştırılabilir dosya, SUMO_HOME) döndürür ve traci yolunu ekler."""
    exe = "sumo-gui" if gui else "sumo"

    home = next(
        (p for p in _CANDIDATE_HOMES if p and os.path.isdir(os.path.join(p, "tools"))),
        None,
    )

    binary = shutil.which(exe)
    if binary is None and home:
        for name in (exe + ".exe", exe):
            cand = os.path.join(home, "bin", name)
            if os.path.exists(cand):
                binary = cand
                break

    if binary is None:
        raise RuntimeError(
            f"'{exe}' bulunamadı. SUMO'yu kurun veya SUMO_HOME ortam değişkenini ayarlayın."
        )

    if home is None:
        # PATH'te ikili dosya var ama SUMO_HOME yok: bin/'in üst klasörünü dene
        guess = os.path.dirname(os.path.dirname(os.path.abspath(binary)))
        if os.path.isdir(os.path.join(guess, "tools")):
            home = guess
    if home is None:
        raise RuntimeError("SUMO_HOME bulunamadı (tools klasörü yok).")

    os.environ["SUMO_HOME"] = home
    tools = os.path.join(home, "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    return binary, home
