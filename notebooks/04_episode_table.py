# %% [markdown]
# # 04 - Tableau des épisodes d'irrigation et mesures précédentes
# Exploration : ce tableau n'est PAS encore le jeu d'entraînement.

# %%
import sys
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

cwd = Path.cwd()
ROOT = cwd if (cwd / "dataset").exists() else cwd.parent
sys.path.insert(0, str(ROOT))
from ml_model.data_loading import load_all
from ml_model.events import build_episode_table

water, soil, env = load_all(verbose=False)
DOCS = ROOT / "docs"
PROCESSED = ROOT / "dataset" / "processed"
PROCESSED.mkdir(parents=True, exist_ok=True)

FEATURES = ["soil_hum_pre1h", "soil_temp_pre1h", "air_temp_pre1h",
            "air_rh_pre1h", "air_temp_max_24h", "air_rh_mean_24h"]

tables = {}
for tol in (3, 48):
    t = build_episode_table(water, soil, env, tol)
    tables[tol] = t
    t.to_csv(PROCESSED / f"episodes_tol{tol}.csv", index=False)

# %% [markdown]
# ## 1. Combien d'épisodes ? (tolérance 3 = séances, 48 = journées d'irrigation)

# %%
for tol, t in tables.items():
    print(f"=== tolérance {tol} relevés ({tol * 10} min) ===")
    print("Épisodes par ligne (tous)      :", t.groupby("line").size().to_dict())
    apres = t[t["after_bloom"]]
    print("Épisodes par ligne (>= 10/07)  :", apres.groupby("line").size().to_dict())
    print("Valeurs manquantes des variables d'entrée :")
    print(t[FEATURES].isna().sum().to_string())
    print()

# %% [markdown]
# ## 2. Ligne 1 depuis le 10 juillet (journées d'irrigation, tolérance 48)

# %%
t48 = tables[48]
sub = t48[(t48["line"] == 1) & t48["after_bloom"]]
print("Nombre d'épisodes :", len(sub))
print("\nVolume par épisode (unités du compteur) :")
print(sub["volume"].describe().round(1).to_string())
print("\nÉpisodes de la ligne 1 (début, volume, durée) :")
print(sub[["start", "volume", "duration_min", "n_stable_inside"]].round(0).to_string(index=False))

# %% [markdown]
# ## 3. Humidité du sol avant irrigation, par parcelle (effet du régime ?)

# %%
apres = t48[t48["after_bloom"]]
print(apres.groupby("line")[["soil_hum_pre1h", "soil_temp_pre1h"]].agg(["mean", "std"]).round(2).to_string())

# %% [markdown]
# ## 4. Corrélations de rang, ligne 1 (INDICATIF : n très petit)

# %%
cols = ["volume"] + FEATURES
print(sub[cols].corr(method="spearman")["volume"].round(2).to_string())

# %%
fig, axes = plt.subplots(1, 2, figsize=(11, 4))
axes[0].scatter(sub["soil_hum_pre1h"], sub["volume"])
axes[0].set_xlabel("humidité du sol, 1 h avant (%)")
axes[0].set_ylabel("volume de l'épisode (unités du compteur)")
axes[1].scatter(sub["air_temp_max_24h"], sub["volume"])
axes[1].set_xlabel("température max de l'air, 24 h avant (°C)")
axes[1].set_ylabel("volume de l'épisode (unités du compteur)")
plt.suptitle("Ligne 1, depuis le 10/07, journées d'irrigation")
plt.tight_layout()
plt.savefig(DOCS / "04_volume_vs_features_ligne1.png", dpi=120)
plt.show()