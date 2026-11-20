# %% [markdown]
# # 02 - Événements d'irrigation
# Exploration uniquement : AUCUNE cible, AUCUN modèle ici.
# Unité du compteur : "m3" selon les auteurs, mais valeurs incompatibles -> à confirmer.

# %%
import sys
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

cwd = Path.cwd()
ROOT = cwd if (cwd / "dataset").exists() else cwd.parent
sys.path.insert(0, str(ROOT))
from ml_model.data_loading import load_all

water, soil, env = load_all(verbose=False)
DOCS = ROOT / "docs"
PROCESSED = ROOT / "dataset" / "processed"
PROCESSED.mkdir(parents=True, exist_ok=True)
print("Eau :", len(water), "| Sol :", len(soil), "| Air :", len(env))

# %% [markdown]
# ## 1. Les diminutions du compteur (anomalies)

# %%
for ligne in (1, 2, 3):
    d = water[water.line == ligne].reset_index(drop=True)
    dv = d["current_volume"].diff()
    idx = dv[dv < 0].index
    print(f"Ligne {ligne} : {len(idx)} diminution(s)")
    for i in idx:
        print(d.loc[i - 2:i + 2, ["time", "current_volume"]].to_string(), "\n")

# %% [markdown]
# ## 2. Extraction des événements
# Un événement = suite de relevés consécutifs où le compteur augmente.
# - start : heure du relevé PRÉCÉDENT la première hausse (l'irrigation a commencé après)
# - end : heure du dernier relevé avec hausse
# - max_gap_s : plus grand écart entre deux relevés dans l'événement (trou de mesure)

# %%
def extract_events(df_line):
    d = df_line.sort_values("time").reset_index(drop=True).copy()
    d["prev_time"] = d["time"].shift()
    d["dt_s"] = d["time"].diff().dt.total_seconds()
    d["dv"] = d["current_volume"].diff()
    d.loc[d["dv"] < 0, "dv"] = 0          # anomalies traitées comme 0 (signalées plus haut)
    d["is_irr"] = d["dv"] > 0
    debut = d["is_irr"] & ~d["is_irr"].shift(fill_value=False)
    d["event_id"] = debut.cumsum()
    ev = (d[d["is_irr"]].groupby("event_id")
          .agg(start=("prev_time", "first"), end=("time", "last"),
               volume=("dv", "sum"), n_readings=("dv", "size"),
               max_gap_s=("dt_s", "max")))
    ev["duration_min"] = (ev["end"] - ev["start"]).dt.total_seconds() / 60
    return d, ev


dvs, liste = {}, []
for ligne in (1, 2, 3):
    d, ev = extract_events(water[water.line == ligne])
    ev.insert(0, "line", ligne)
    dvs[ligne] = d
    liste.append(ev)
events = pd.concat(liste, ignore_index=True)

print("Compteur final par ligne :")
print(water.groupby("line")["current_volume"].max().to_string())
print("\nSomme des hausses par ligne (doit être proche du compteur final) :")
print(events.groupby("line")["volume"].sum().to_string())
print("\nNombre d'événements par ligne :")
print(events.groupby("line").size().to_string())

# %% [markdown]
# ## 3. Taille et durée des événements

# %%
print("Volume par événement (unités du compteur) :")
print(events.groupby("line")["volume"].describe().round(1).to_string())
print("\nDurée par événement (minutes) :")
print(events.groupby("line")["duration_min"].describe().round(1).to_string())
print("\nÉvénements avec un trou de mesure > 15 min :")
print((events["max_gap_s"] > 900).groupby(events["line"]).sum().to_string())

# %% [markdown]
# ## 4. À quelle heure démarre l'irrigation ? (ligne 1)

# %%
heures = events[events.line == 1]["start"].dt.hour.value_counts().sort_index()
print("Heure de début (heure locale) -> nombre d'événements :")
print(heures.to_string())

# %% [markdown]
# ## 5. Volumes par jour et par semaine : les trois lignes divergent-elles ?

# %%
daily = pd.DataFrame({
    f"ligne{l}": dvs[l].set_index("time")["dv"].resample("D").sum() for l in (1, 2, 3)
})
weekly = daily.resample("W").sum()
weekly["ratio_2_sur_1"] = (weekly["ligne2"] / weekly["ligne1"]).where(weekly["ligne1"] > 0).round(2)
weekly["ratio_3_sur_1"] = (weekly["ligne3"] / weekly["ligne1"]).where(weekly["ligne1"] > 0).round(2)
print(weekly.round(2).to_string())

# %%
fig, axes = plt.subplots(1, 2, figsize=(13, 4))
daily.plot(ax=axes[0])
axes[0].set_title("Volume journalier (unités du compteur)")
axes[0].set_ylabel("volume par jour")
heures.plot(kind="bar", ax=axes[1])
axes[1].set_title("Heure de début des irrigations (ligne 1)")
axes[1].set_xlabel("heure locale")
axes[1].set_ylabel("nombre d'événements")
plt.tight_layout()
plt.savefig(DOCS / "02_events_overview.png", dpi=120)
plt.show()

# %% [markdown]
# ## 6. Qualité du capteur de sol (valeurs à 0)

# %%
for ligne in (1, 2, 3):
    s = soil[soil.line == ligne]
    positif = s.loc[s["humidity"] > 0, "humidity"]
    print(f"Ligne {ligne} : humidity==0 -> {int((s['humidity'] == 0).sum())}"
          f" | EC==0 -> {int((s['electrical_conductivity'] == 0).sum())}"
          f" | humidity min (>0) = {positif.min()}")

print("\nHumidité du sol par parcelle :")
print(soil.groupby("line")["humidity"].describe().round(1).to_string())

# %% [markdown]
# ## 7. Sauvegarde des événements (donnée intermédiaire, PAS une cible)

# %% [markdown]
# ## 7. Sauvegarde des événements (donnée intermédiaire, PAS une cible)
# ATTENTION : version PRÉLIMINAIRE, sans correction du bruit du compteur (cummax).
# Ne pas utiliser dans le pipeline final : voir ml_model/events.py.

# %%
EVENTS_FILE = PROCESSED / "irrigation_events_PRELIMINARY_do_not_use.csv"
events.to_csv(EVENTS_FILE, index=False)
print("Sauvegardé :", EVENTS_FILE, "|", len(events), "événements")
print("Rappel : fichier PRÉLIMINAIRE (bruit du compteur non corrigé), à ne pas utiliser.")