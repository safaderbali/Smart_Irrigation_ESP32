# %% [markdown]
# # 03 - Définition d'un événement : sensibilité à la tolérance de pause
# Question : un relevé stable entre deux hausses = une irrigation interrompue ou deux ?
# Exploration uniquement : AUCUNE cible, AUCUN modèle.

# %%
import sys
from pathlib import Path
import numpy as np
import pandas as pd

cwd = Path.cwd()
ROOT = cwd if (cwd / "dataset").exists() else cwd.parent
sys.path.insert(0, str(ROOT))
from ml_model.data_loading import load_all

water, soil, env = load_all(verbose=False)


def prepare_line(df_line, denoise=True):
    """Prépare une ligne : volume (avec ou sans cummax), hausses dv, écarts de temps."""
    d = df_line.sort_values("time").reset_index(drop=True).copy()
    d["volume"] = d["current_volume"].cummax() if denoise else d["current_volume"]
    d["dv"] = d["volume"].diff().fillna(0).clip(lower=0)
    d["dt_s"] = d["time"].diff().dt.total_seconds()
    d["prev_time"] = d["time"].shift()
    return d


def extract_events(d, tol=0):
    """Regroupe les relevés avec hausse en événements.
    tol = nombre maximal de relevés STABLES tolérés à l'intérieur d'un même événement.
    tol=0 : méthode actuelle (relevés consécutifs uniquement)."""
    pos = d.index[d["dv"] > 0].to_numpy()
    nouveau = np.r_[True, (np.diff(pos) - 1) > tol]
    d_pos = d.loc[pos].copy()
    d_pos["event_id"] = np.cumsum(nouveau)
    rows = []
    for eid, g in d_pos.groupby("event_id"):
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


# %% [markdown]
# ## A. Effet du bruit de +/-1 (cummax) : avant / après

# %%
for ligne in (1, 2, 3):
    brut = prepare_line(water[water.line == ligne], denoise=False)
    propre = prepare_line(water[water.line == ligne], denoise=True)
    e_brut, e_propre = extract_events(brut, 0), extract_events(propre, 0)
    print(f"Ligne {ligne} : compteur final={int(propre['volume'].iloc[-1])}"
          f" | somme des hausses brut={brut['dv'].sum():.0f} propre={propre['dv'].sum():.0f}"
          f" | événements brut={len(e_brut)} propre={len(e_propre)}"
          f" | volume min brut={e_brut['volume'].min():.0f} propre={e_propre['volume'].min():.0f}")

# On utilise désormais le compteur nettoyé (cummax) pour la suite
lines = {l: prepare_line(water[water.line == l]) for l in (1, 2, 3)}

print("\nPlus petits incréments positifs (valeur -> nombre de relevés) :")
for l, d in lines.items():
    print(f"Ligne {l} :", d.loc[d["dv"] > 0, "dv"].astype(int).value_counts().sort_index().head(8).to_dict())

events0 = pd.concat([extract_events(d, 0).assign(line=l) for l, d in lines.items()],
                    ignore_index=True)
print("\nÉvénements de volume <= 10 (méthode actuelle) :")
print(events0[events0["volume"] <= 10][["line", "start", "end", "volume", "n_increase"]].to_string())

# %% [markdown]
# ## B. Pauses entre deux événements consécutifs (méthode actuelle, tol=0)
# pause = durée pendant laquelle le compteur reste stable entre deux événements (minutes).
# ~10 min = 1 relevé stable ; ~20 min = 2 relevés, etc.

# %%
pauses = {}
for l, d in lines.items():
    ev = extract_events(d, 0)
    p = ((ev["start"].shift(-1) - ev["end"]).dt.total_seconds() / 60).dropna()
    pauses[l] = p
    print(f"Ligne {l} ({len(p)} pauses, en minutes) :", sorted(p.round(0).astype(int).tolist()))

bins = [0, 15, 25, 35, 65, 125, 365, 1445, 10**7]
labels = ["~10 min", "~20 min", "~30 min", "40-65 min", "1-2 h", "2-6 h", "6-24 h", ">24 h"]
tab = pd.DataFrame({
    f"ligne{l}": pd.cut(p, bins=bins, labels=labels).value_counts().reindex(labels)
    for l, p in pauses.items()
})
print("\nRépartition des pauses :")
print(tab.to_string())

# %% [markdown]
# ## C. Sensibilité : nombre d'événements selon la tolérance de pause
# tol = nombre de relevés stables tolérés (1 relevé ~ 10 min).

# %%
rows = []
for tol in (0, 1, 2, 3, 6, 12, 24, 48):
    for l, d in lines.items():
        ev = extract_events(d, tol)
        rows.append({
            "tol_releves": tol, "tol_min": tol * 10, "line": l,
            "n_events": len(ev),
            "volume_median": ev["volume"].median(),
            "duree_median_min": ev["duration_min"].median(),
            "duree_max_min": ev["duration_min"].max(),
        })
sens = pd.DataFrame(rows)
print(sens.round(0).to_string(index=False))

# %% [markdown]
# ## D. Les événements les plus longs (méthode actuelle)

# %%
for l, d in lines.items():
    ev = extract_events(d, 0).sort_values("duration_min", ascending=False).head(4)
    print(f"\nLigne {l} - 4 plus longs :")
    print(ev[["start", "end", "duration_min", "volume", "n_increase", "max_gap_s"]]
          .round(0).to_string(index=False))

# %% [markdown]
# ## E. Rapports de volume avant / après le 10 juillet (début des régimes)

# %%
debut = pd.Timestamp("2023-07-10", tz="Europe/Rome")
avant = {l: d.loc[d["time"] < debut, "dv"].sum() for l, d in lines.items()}
apres = {l: d.loc[d["time"] >= debut, "dv"].sum() for l, d in lines.items()}
print("Volume avant le 10 juillet :", {l: int(v) for l, v in avant.items()})
print("Volume depuis le 10 juillet :", {l: int(v) for l, v in apres.items()})
print(f"Rapport ligne2/ligne1 depuis le 10/07 : {apres[2] / apres[1]:.3f}")
print(f"Rapport ligne3/ligne1 depuis le 10/07 : {apres[3] / apres[1]:.3f}")
print(f"Rapport ligne2/ligne1 avant le 10/07  : {avant[2] / avant[1]:.3f}")
print(f"Rapport ligne3/ligne1 avant le 10/07  : {avant[3] / avant[1]:.3f}")