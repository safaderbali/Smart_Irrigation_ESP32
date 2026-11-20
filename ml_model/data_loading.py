"""Chargement et nettoyage des CSV du dataset tomate (Stuard, Parma, 2023).

Utilisation :
    from ml_model.data_loading import load_all
    water, soil, env = load_all()
"""
from pathlib import Path
import pandas as pd

# Colonnes qui doivent être numériques dans chaque fichier
COLS_NUM = {
    "stuard_water_meter_data.csv": ["id", "ts_generation", "line", "current_volume"],
    "stuard_soil_data.csv": ["id", "ts_generation", "line",
                              "electrical_conductivity", "humidity",
                              "temperature", "battery"],
    "stuard_environmental_data.csv": ["id", "ts_generation", "co2", "humidity",
                                       "pressure", "temperature", "battery"],
}


def find_raw_dir():
    """Trouve dataset/raw/tomato, que l'on lance depuis la racine ou notebooks/."""
    cwd = Path.cwd()
    for base in (cwd, cwd.parent):
        candidat = base / "dataset" / "raw" / "tomato"
        if candidat.exists():
            return candidat
    raise FileNotFoundError(
        "dataset/raw/tomato introuvable. Lance depuis la racine du projet ou notebooks/."
    )


def load_csv(nom, raw_dir=None, verbose=True):
    """Lit un CSV, retire les en-têtes répétés, force les types numériques."""
    raw_dir = raw_dir or find_raw_dir()
    df = pd.read_csv(raw_dir / nom, na_values=["NULL"], dtype=str)
    if verbose:
        print(f"--- {nom} : {len(df)} lignes lues ---")

    # 1) En-têtes répétés au milieu du fichier (colonne 'id' égale au texte 'id')
    entetes = df["id"] == "id"
    df = df[~entetes].copy()
    if verbose:
        print("En-têtes répétés retirés :", int(entetes.sum()))

    # 2) Conversion numérique ; toute valeur non convertible devient NaN et est signalée
    for col in COLS_NUM[nom]:
        avant = df[col].notna().sum()
        df[col] = pd.to_numeric(df[col], errors="coerce")
        perdus = avant - df[col].notna().sum()
        if perdus > 0:
            print(f"  ATTENTION {col} : {perdus} valeur(s) non numérique(s) -> NaN")

    # 3) Lignes sans horodatage valide : inutilisables
    sans_ts = int(df["ts_generation"].isna().sum())
    if sans_ts:
        print("Lignes sans horodatage retirées :", sans_ts)
    df = df[df["ts_generation"].notna()].copy()
    df["ts_generation"] = df["ts_generation"].astype("int64")

    # 4) Temps en heure locale italienne (ms depuis 1970, UTC)
    df["time"] = (
        pd.to_datetime(df["ts_generation"], unit="ms", utc=True)
        .dt.tz_convert("Europe/Rome")
    )
    return df.sort_values("time").reset_index(drop=True)


def load_all(verbose=True):
    """Retourne (water, soil, env), tous nettoyés."""
    raw_dir = find_raw_dir()
    water = load_csv("stuard_water_meter_data.csv", raw_dir, verbose)
    soil = load_csv("stuard_soil_data.csv", raw_dir, verbose)
    env = load_csv("stuard_environmental_data.csv", raw_dir, verbose)
    return water, soil, env