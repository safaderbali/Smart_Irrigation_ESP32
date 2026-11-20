# %% [markdown]
# # 05 - Diagnostic pour la construction de la cible
# Exploration uniquement : AUCUN modèle, AUCUN entraînement.

# %%
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

cwd = Path.cwd()
ROOT = cwd if (cwd / "dataset").exists() else cwd.parent
sys.path.insert(0, str(ROOT))
from ml_model.data_loading import load_all
from ml_model.events import build_episode_table, REGIME_FACTOR

water, soil, env = load_all(verbose=False)
DOCS = ROOT / "docs"

TOL = 48           # journées d'irrigation (validé)
MIN_VOLUME = 100   # seuil PROVISOIRE : en dessous, ce n'est pas un cycle d'irrigation

t = build_episode_table(water, soil, env, TOL)
t["day"] = t["start"].dt.strftime("%Y-%m-%d")

# %% [markdown]
# ## A. Seuil de volume minimal : ce qui est exclu

# %%
post = t[t["after_bloom"]]
print("4 plus petits volumes par ligne, depuis le 10/07 :")
for l in (1, 2, 3):
    print(f"Ligne {l} :", sorted(post.loc[post.line == l, "volume"].round(0).astype(int))[:4])

print(f"\nÉpisodes exclus (volume < {MIN_VOLUME}) :")
exclus = post[post["volume"] < MIN_VOLUME]
print(exclus[["line", "start", "volume", "duration_min"]].to_string(index=False)
      if len(exclus) else "aucun")

ok = post[post["volume"] >= MIN_VOLUME].copy()
print("\nÉpisodes retenus par ligne :", ok.groupby("line").size().to_dict())

# %% [markdown]
# ## B. Les trois lignes, jour par jour

# %%
pv = ok.pivot_table(index="day", columns="line", values="volume", aggfunc="sum")
pv.columns = [f"v{c}" for c in pv.columns]
pv["ratio2_1"] = pv["v2"] / pv["v1"]
pv["ratio3_1"] = pv["v3"] / pv["v1"]
print(pv.round(2).to_string())

complet = pv.dropna(subset=["v1", "v2", "v3"]).copy()
print("\nJours avec les 3 lignes :", len(complet), "sur", len(pv))
print("Rapports (nominal : 0.6 et 0.3) :")
print(complet[["ratio2_1", "ratio3_1"]].describe().round(2).to_string())

# %% [markdown]
# ## C. Les 3 estimations d'un même jour s'accordent-elles ?
# R_ligne = volume / facteur de régime (1, 0.6, 0.3). CV = écart-type / moyenne.

# %%
for l, f in REGIME_FACTOR.items():
    complet[f"R{l}"] = complet[f"v{l}"] / f
complet["R_mean"] = complet[["R1", "R2", "R3"]].mean(axis=1)
complet["CV"] = complet[["R1", "R2", "R3"]].std(axis=1) / complet["R_mean"]
print(complet[["R1", "R2", "R3", "R_mean", "CV"]].round(2).to_string())
print("\nCV moyen :", round(complet["CV"].mean(), 2),
      "| CV médian :", round(complet["CV"].median(), 2))

# %% [markdown]
# ## D. Temps écoulé depuis la dernière irrigation et météo de l'intervalle (ligne 1)

# %%
l1 = t[t.line == 1].sort_values("start").reset_index(drop=True)
cols_new = ["days_since_prev", "tmean_interval", "tmax_interval", "rh_interval"]
rows = []
for i in range(len(l1)):
    if i == 0:
        rows.append([np.nan] * 4)
        continue
    t0, t1 = l1.loc[i - 1, "end"], l1.loc[i, "start"]
    a = env[(env["time"] > t0) & (env["time"] <= t1)]
    rows.append([(t1 - t0).total_seconds() / 86400,
                 a["temperature"].mean(), a["temperature"].max(), a["humidity"].mean()])
l1 = l1.join(pd.DataFrame(rows, columns=cols_new))

sub = l1[l1["after_bloom"] & (l1["volume"] >= MIN_VOLUME)].copy()
print("Épisodes de la ligne 1 retenus :", len(sub))
print(sub[["start", "volume", "days_since_prev", "tmean_interval"]]
      .assign(start=sub["start"].dt.strftime("%m-%d %H:%M"))
      .round(2).to_string(index=False))

# %% [markdown]
# ## E. Corrélations de rang (INDICATIF : n très petit)

# %%
feats = ["soil_hum_pre1h", "soil_temp_pre1h", "air_temp_pre1h", "air_rh_pre1h",
         "air_temp_max_24h", "air_rh_mean_24h",
         "days_since_prev", "tmean_interval", "tmax_interval", "rh_interval", "hour_start"]


def spearman(df):
    return df[["volume"] + feats].corr(method="spearman")["volume"].drop("volume").round(2)


n = len(sub)
sans_max = sub.drop(sub["volume"].idxmax())
res = pd.DataFrame({"tous": spearman(sub), "sans_le_plus_gros": spearman(sans_max)})
print(f"n = {n} | seuil indicatif de significativité à 5 % : |rho| > {1.96 / np.sqrt(n - 1):.2f}")
print(res.to_string())

# %%
fig, ax = plt.subplots(1, 2, figsize=(12, 4))
ax[0].scatter(sub["days_since_prev"], sub["volume"])
ax[0].set_xlabel("jours depuis la fin de l'irrigation précédente")
ax[0].set_ylabel("volume (unités du compteur)")
ax[0].set_title("Ligne 1 depuis le 10/07")
complet[["R1", "R2", "R3"]].plot(ax=ax[1], marker="o")
ax[1].set_title("Recommandation équivalente R = volume / facteur")
ax[1].tick_params(axis="x", rotation=60)
plt.tight_layout()
plt.savefig(DOCS / "05_target_diagnostics.png", dpi=120)
plt.show()