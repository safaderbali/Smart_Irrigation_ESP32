# %% [markdown]
# # 01 - Exploration du dataset tomate (Stuard, Parma, 2023)
# Objectif : comprendre les fichiers AVANT de construire une cible.
# Aucune cible ni aucun modèle dans ce fichier.

# %%
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

# Le dossier de travail peut être la racine du projet ou notebooks/
RAW = Path("dataset/raw/tomato")
DOCS = Path("docs")
if not RAW.exists():
    RAW = Path("../dataset/raw/tomato")
    DOCS = Path("../docs")
print("Dossier utilisé :", RAW.resolve())
print("Existe :", RAW.exists())

# Colonnes qui doivent être numériques dans chaque fichier
COLS_NUM = {
    "stuard_water_meter_data.csv": ["id", "ts_generation", "line", "current_volume"],
    "stuard_soil_data.csv": ["id", "ts_generation", "line",
                              "electrical_conductivity", "humidity",
                              "temperature", "battery"],
    "stuard_environmental_data.csv": ["id", "ts_generation", "co2", "humidity",
                                       "pressure", "temperature", "battery"],
}

def charger(nom):
    """Lit un CSV, retire les en-têtes répétés, force les types numériques."""
    df = pd.read_csv(RAW / nom, na_values=["NULL"], dtype=str)
    print(f"\n--- {nom} : {len(df)} lignes lues ---")

    # 1) En-têtes répétés au milieu du fichier : la colonne 'id' vaut le texte 'id'
    entetes = df["id"] == "id"
    print("En-têtes répétés retirés :", int(entetes.sum()))
    df = df[~entetes].copy()

    # 2) Conversion numérique ; toute valeur non convertible devient NaN et est signalée
    for col in COLS_NUM[nom]:
        avant = df[col].notna().sum()
        df[col] = pd.to_numeric(df[col], errors="coerce")
        perdus = avant - df[col].notna().sum()
        if perdus > 0:
            print(f"  ATTENTION {col} : {perdus} valeur(s) non numérique(s) -> NaN")

    # 3) Lignes sans horodatage valide : impossibles à utiliser
    n_sans_ts = int(df["ts_generation"].isna().sum())
    if n_sans_ts:
        print("Lignes sans horodatage retirées :", n_sans_ts)
    df = df[df["ts_generation"].notna()].copy()
    df["ts_generation"] = df["ts_generation"].astype("int64")

    # 4) Temps en heure locale italienne (ms depuis 1970, UTC)
    df["time"] = (
        pd.to_datetime(df["ts_generation"], unit="ms", utc=True)
        .dt.tz_convert("Europe/Rome")
    )
    df = df.sort_values("time").reset_index(drop=True)

    # 5) Doublons (même horodatage et même ligne)
    cles = ["ts_generation", "line"] if "line" in df.columns else ["ts_generation"]
    print("Doublons (même horodatage et même ligne) :", int(df.duplicated(cles).sum()))
    print("Types :", dict(df.dtypes.astype(str)))
    return df

water = charger("stuard_water_meter_data.csv")
soil = charger("stuard_soil_data.csv")
env = charger("stuard_environmental_data.csv")

# %% [markdown]
# ## 1. Taille, période, valeurs manquantes

# %%
for nom, df in [("water", water), ("soil", soil), ("env", env)]:
    print(f"=== {nom} : {len(df)} lignes ===")
    print("Début :", df["time"].min())
    print("Fin   :", df["time"].max())
    manquants = df.isna().sum()
    manquants = manquants[manquants > 0]
    print("Manquants par colonne :")
    print(manquants.to_string() if len(manquants) else "aucun")
    print()

# %% [markdown]
# ## 2. Lignes disponibles et statistiques

# %%
print("Relevés par parcelle (water) :")
print(water.groupby("line").size().to_string())
print("\nRelevés par parcelle (soil) :")
print(soil.groupby("line").size().to_string())

print("\nStatistiques sol (toutes parcelles) :")
print(soil[["electrical_conductivity", "humidity", "temperature"]].describe().round(2))

print("\nHumidité du sol par parcelle :")
print(soil.groupby("line")["humidity"].describe().round(2))

print("\nStatistiques air :")
print(env[["humidity", "temperature", "co2", "pressure"]].describe().round(2))

# %% [markdown]
# ## 3. Fréquence des relevés (intervalle entre deux mesures, en secondes)

# %%
for nom, df in [("water ligne 1", water[water.line == 1]),
                ("soil ligne 1", soil[soil.line == 1]),
                ("env", env)]:
    dt = df["time"].diff().dt.total_seconds().dropna()
    print(f"--- {nom} ---")
    print(dt.describe().round(1).to_string())
    print("Intervalles > 15 min :", int((dt > 900).sum()))
    print()

# %% [markdown]
# ## 4. Le compteur d'eau est-il cumulatif ?
# Si la valeur ne fait que croître, c'est un cumul.
# Sinon, c'est un volume par intervalle.

# %%
for ligne in [1, 2, 3]:
    v = water[water.line == ligne]["current_volume"]
    d = v.diff().dropna()
    print(f"Ligne {ligne} : min={v.min()}  max={v.max()}  "
          f"diminutions={int((d < 0).sum())}  hausses={int((d > 0).sum())}  "
          f"stables={int((d == 0).sum())}  valeurs distinctes={v.nunique()}")

# %%
fig, ax = plt.subplots(figsize=(11, 4))
for ligne in [1, 2, 3]:
    d = water[water.line == ligne]
    ax.plot(d["time"], d["current_volume"], label=f"Ligne {ligne}")
ax.set_title("current_volume par ligne (brut)")
ax.set_ylabel("current_volume")
ax.legend()
plt.tight_layout()
plt.savefig(DOCS / "01_current_volume_brut.png", dpi=120)
plt.show()