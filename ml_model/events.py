"""Extraction des événements d'irrigation à partir du compteur cumulatif.

Utilisation :
    from ml_model.events import build_episode_table
"""
import numpy as np
import pandas as pd

# Date PROVISOIRE de début des régimes (estimée à partir des volumes hebdomadaires).
BLOOM_START = pd.Timestamp("2023-07-10", tz="Europe/Rome")
# Facteurs nominaux de l'article : 100 %, 60 %, 30 % de la recommandation Irriframe.
REGIME_FACTOR = {1: 1.0, 2: 0.6, 3: 0.3}


def prepare_line(df_line, denoise=True):
    """Prépare une ligne : volume (cummax pour neutraliser le bruit de +/-1),
    hausses dv, écarts de temps."""
    d = df_line.sort_values("time").reset_index(drop=True).copy()
    d["volume"] = d["current_volume"].cummax() if denoise else d["current_volume"]
    d["dv"] = d["volume"].diff().fillna(0).clip(lower=0)
    d["dt_s"] = d["time"].diff().dt.total_seconds()
    d["prev_time"] = d["time"].shift()
    return d


def extract_events(d, tol=0):
    """Regroupe les relevés avec hausse en événements.
    tol = nombre maximal de relevés STABLES tolérés dans un même événement
    (1 relevé = environ 10 minutes)."""
    pos = d.index[d["dv"] > 0].to_numpy()
    nouveau = np.r_[True, (np.diff(pos) - 1) > tol]
    d_pos = d.loc[pos].copy()
    d_pos["event_id"] = np.cumsum(nouveau)
    rows = []
    for _, g in d_pos.groupby("event_id"):
        i0, i1 = g.index[0], g.index[-1]
        rows.append({
            "start": g["prev_time"].iloc[0],     # relevé précédant la 1re hausse
            "end": g["time"].iloc[-1],           # dernier relevé avec hausse
            "volume": g["dv"].sum(),
            "n_increase": len(g),
            "n_stable_inside": (i1 - i0 + 1) - len(g),
            "max_gap_s": d.loc[i0:i1, "dt_s"].max(),
        })
    ev = pd.DataFrame(rows)
    ev["duration_min"] = (ev["end"] - ev["start"]).dt.total_seconds() / 60
    return ev


def build_episode_table(water, soil, env, tol):
    """Une ligne par épisode : volume + mesures de sol et d'air AVANT le début."""
    soil = soil.copy()
    soil.loc[soil["humidity"] <= 0, "humidity"] = np.nan   # défauts de capteur (0 %)
    h1, h24 = pd.Timedelta(hours=1), pd.Timedelta(hours=24)
    rows = []
    for line in (1, 2, 3):
        d = prepare_line(water[water.line == line])
        ev = extract_events(d, tol)
        s = soil[soil.line == line]
        for e in ev.itertuples(index=False):
            t = e.start
            s1 = s[(s["time"] > t - h1) & (s["time"] <= t)]
            a1 = env[(env["time"] > t - h1) & (env["time"] <= t)]
            a24 = env[(env["time"] > t - h24) & (env["time"] <= t)]
            rows.append({
                "line": line,
                "start": e.start, "end": e.end,
                "volume": e.volume, "duration_min": e.duration_min,
                "n_increase": e.n_increase, "n_stable_inside": e.n_stable_inside,
                "max_gap_s": e.max_gap_s,
                "soil_hum_pre1h": s1["humidity"].mean(),
                "soil_temp_pre1h": s1["temperature"].mean(),
                "air_temp_pre1h": a1["temperature"].mean(),
                "air_rh_pre1h": a1["humidity"].mean(),
                "air_temp_max_24h": a24["temperature"].max(),
                "air_rh_mean_24h": a24["humidity"].mean(),
                "n_soil_pre1h": int(s1["humidity"].notna().sum()),
                "n_air_pre1h": len(a1),
                "n_air_24h": len(a24),
                "hour_start": t.hour,
                "regime_factor": REGIME_FACTOR[line],
                "after_bloom": bool(t >= BLOOM_START),
            })
    return pd.DataFrame(rows)