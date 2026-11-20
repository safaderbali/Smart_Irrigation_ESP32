# %% [markdown]
# # 06 - Résultats du leave-one-day-out (étape 2.2)
# Ce script LIT ml_model/results/loo_predictions.csv. Il ne réentraîne AUCUN modèle
# et n'applique PAS le verdict de la règle (étape 2.3).
#
# Lecture des différences : diff = MAE(premier modèle) - MAE(second modèle).
#   diff négative -> le premier modèle a la plus petite erreur.
# Unité : unités du compteur (u.c.), jamais des litres (unité non résolue).

# %%
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from sklearn.metrics import r2_score

cwd = Path.cwd()
ROOT = cwd if (cwd / "dataset").exists() else cwd.parent
RESULTS = ROOT / "ml_model" / "results"
DOCS = ROOT / "docs"
DOCS.mkdir(exist_ok=True)
PRED_FILE = RESULTS / "loo_predictions.csv"

MAIN_SEED = 42
SEEDS = [MAIN_SEED, 1, 2, 3, 4]
MODELS = ["mean", "linear", "rf_A", "rf_B"]
ANALYSES = ["17j", "16j"]
HIGH_LEVERAGE_DAY = "2023-07-21"
N_BOOT = 10_000          # rééchantillonnages bootstrap (sur les JOURS)
BOOT_SEED = 12345        # graine du bootstrap : résultats reproductibles

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 30)

if not PRED_FILE.exists():
    raise FileNotFoundError(f"{PRED_FILE} introuvable. Lance d'abord : python -m ml_model.evaluate")

res = pd.read_csv(PRED_FILE)
if len(res) != 396:
    raise ValueError(f"{len(res)} lignes au lieu de 396 : relancer python -m ml_model.evaluate")

# %% [markdown]
# ## 0. Contrôles d'intégrité du fichier de prédictions (lecture seule)
# Ces contrôles ne modifient AUCUNE donnée et AUCUN résultat. Si l'un échoue, le script
# s'arrête ICI, avant tout calcul de métrique.

# %%
def integrity_checks(df):
    """Retourne la liste des contrôles sous la forme (nom, réussi, détail).
    Travaille sur une copie : `df` n'est jamais modifié."""
    out = []

    def add(name, ok, detail=""):
        out.append((name, bool(ok), detail))

    needed = ["analysis", "model", "seed", "day", "y_true", "y_pred", "abs_error"]
    absent = [c for c in needed if c not in df.columns]
    add("Colonnes attendues présentes", not absent, f"absentes : {absent}" if absent else "")
    if absent:
        return out                      # impossible de continuer sans ces colonnes

    d = df.copy()
    d["_seed"] = d["seed"].fillna(-1.0)   # clé de graine sans NaN (références : -1)

    # ---- 1. Valeurs manquantes ou non numériques
    cles = ["analysis", "model", "day", "y_true", "y_pred", "abs_error"]
    n_nan = d[cles].isna().sum()
    add("Aucune valeur manquante (analysis, model, day, y_true, y_pred, abs_error)",
        n_nan.sum() == 0, str(n_nan[n_nan > 0].to_dict()) if n_nan.sum() else "")
    num = d[["y_true", "y_pred", "abs_error"]].apply(pd.to_numeric, errors="coerce")
    n_bad = int((~np.isfinite(num.to_numpy(dtype=float))).sum())
    add("y_true, y_pred, abs_error numériques et finis", n_bad == 0,
        f"{n_bad} valeur(s) non finie(s)" if n_bad else "")
    ref_ok = d.loc[d["model"].isin(["mean", "linear"]), "seed"].isna().all()
    rf_ok = d.loc[d["model"].isin(["rf_A", "rf_B"]), "seed"].notna().all()
    add("Graine absente pour les références, présente pour les Random Forest",
        ref_ok and rf_ok)

    # ---- 2. Doublons
    dup = d.duplicated(["analysis", "model", "_seed", "day"], keep=False)
    add("Aucun doublon (analyse, modèle, graine, jour)", dup.sum() == 0,
        f"{int(dup.sum())} ligne(s) concernée(s)" if dup.sum() else "")

    # ---- 3. Présence des modèles attendus, pour chaque analyse et chaque jour
    add("Analyses présentes : exactement 17j et 16j", set(d["analysis"]) == set(ANALYSES),
        str(sorted(set(d["analysis"]))))
    add("Modèles présents : exactement mean, linear, rf_A, rf_B", set(d["model"]) == set(MODELS),
        str(sorted(set(d["model"]))))
    attendu = {("mean", -1.0), ("linear", -1.0)}
    attendu |= {(m, float(s)) for m in ("rf_A", "rf_B") for s in SEEDS}
    n_expected = {"17j": 17, "16j": 16}
    for a in ANALYSES:
        da = d[d["analysis"] == a]
        combos = set(zip(da["model"], da["_seed"]))
        add(f"Analyse {a} : les 12 combinaisons modèle x graine sont présentes",
            combos == attendu,
            (f"manquantes : {sorted(attendu - combos)} ; inattendues : {sorted(combos - attendu)}"
             if combos != attendu else ""))
        jours_ref = set(da.loc[da["model"] == "mean", "day"])
        add(f"Analyse {a} : {n_expected[a]} jours", len(jours_ref) == n_expected[a],
            f"{len(jours_ref)} jours")
        incomplets = []
        for (m, s), g in da.groupby(["model", "_seed"]):
            if len(g) != n_expected[a] or set(g["day"]) != jours_ref:
                incomplets.append((m, s, len(g)))
        add(f"Analyse {a} : chaque modèle et chaque graine couvrent exactement les mêmes jours",
            not incomplets, f"écarts : {incomplets}" if incomplets else "")

    # Graine principale : les 4 modèles, une fois chacun, pour chaque jour
    m42 = d[d["seed"].isna() | (d["seed"] == MAIN_SEED)]
    par_jour = m42.groupby(["analysis", "day"])["model"].agg(lambda s: sorted(s))
    mauvais = [(k, v) for k, v in par_jour.items() if v != sorted(MODELS)]
    add("Graine principale : chaque jour a les 4 modèles, une seule fois", not mauvais,
        f"{len(mauvais)} jour(s) en défaut, par exemple {mauvais[:2]}" if mauvais else "")

    # ---- 4. Cohérence de y_true
    etendue = d.groupby(["analysis", "day"])["y_true"].agg(lambda s: s.max() - s.min())
    add("y_true identique pour tous les modèles et toutes les graines d'un même jour",
        etendue.max() <= 1e-9, f"écart maximal {etendue.max():.3g}")
    yt = d.groupby(["analysis", "day"])["y_true"].first().unstack("analysis")
    commun = yt.dropna()
    ecart = (commun["17j"] - commun["16j"]).abs().max() if len(commun) else np.nan
    add("y_true identique entre les analyses 17j et 16j pour les jours communs",
        len(commun) > 0 and ecart <= 1e-9, f"{len(commun)} jours communs, écart maximal {ecart:.3g}")

    # ---- 5. abs_error = |y_pred - y_true|
    ecart_abs = (num["abs_error"] - (num["y_pred"] - num["y_true"]).abs()).abs()
    add("abs_error = |y_pred - y_true| sur toutes les lignes (tolérance 1e-6)",
        ecart_abs.max() <= 1e-6, f"écart maximal {ecart_abs.max():.2e} sur {len(d)} lignes")
    add("abs_error >= 0", (num["abs_error"] >= 0).all())
    return out


controles = integrity_checks(res)
print("=== Contrôles d'intégrité de loo_predictions.csv ===")
for nom, ok, detail in controles:
    print(f"[{'OK' if ok else 'ÉCHEC'}] {nom}" + (f"  ({detail})" if detail else ""))
n_echecs = sum(1 for _, ok, _ in controles if not ok)
if n_echecs:
    raise ValueError(f"{n_echecs} contrôle(s) d'intégrité en échec : "
                     "ne pas utiliser ces résultats, relancer python -m ml_model.evaluate")
print(f"-> {len(controles)} contrôles, tous réussis.\n")

# %%
# Résultat principal : graine 42 pour les Random Forest, les références n'ont pas de graine
main = res[res["seed"].isna() | (res["seed"] == MAIN_SEED)].copy()
if len(main) != 17 * 4 + 16 * 4:
    raise ValueError("nombre de lignes de la graine principale inattendu.")
print("Prédictions lues :", len(res), "| graine principale :", len(main))


def wide(df, analysis, col):
    """Tableau jours x modèles pour une analyse."""
    d = df[df["analysis"] == analysis]
    return d.pivot(index="day", columns="model", values=col)[MODELS]


# %% [markdown]
# ## 1. Métriques par modèle (graine 42) avec intervalle bootstrap de la MAE
# R² calculé sur l'ensemble des prédictions hors entraînement.
# Intervalle à 95 % : on rééchantillonne les JOURS avec remise (10 000 fois).

# %%
def metrics_row(y, p):
    err = p - y
    return {"n": len(y), "MAE": np.mean(np.abs(err)), "RMSE": np.sqrt(np.mean(err ** 2)),
            "R2": r2_score(y, p), "MedAE": np.median(np.abs(err)), "MaxAE": np.max(np.abs(err))}


boot_store = {}
rows = []
for a in ANALYSES:
    y = wide(main, a, "y_true")["mean"].to_numpy()
    P = wide(main, a, "y_pred")
    E = wide(main, a, "abs_error")
    n = len(E)
    rng = np.random.default_rng(BOOT_SEED)
    idx = rng.integers(0, n, size=(N_BOOT, n))          # jours tirés avec remise
    boot = E.to_numpy()[idx].mean(axis=1)                # (N_BOOT, 4) : MAE de chaque tirage
    boot_store[a] = pd.DataFrame(boot, columns=MODELS)
    lo, hi = np.percentile(boot, [2.5, 97.5], axis=0)
    for k, m in enumerate(MODELS):
        row = metrics_row(y, P[m].to_numpy())
        row.update(analysis=a, model=m, MAE_CI95_low=lo[k], MAE_CI95_high=hi[k])
        # Diagnostic : MAE sur les 16 autres jours, le 21/07 restant dans l'entraînement
        row["MAE_hors_0721"] = E.drop(index=HIGH_LEVERAGE_DAY)[m].mean() if a == "17j" else np.nan
        rows.append(row)

metrics = pd.DataFrame(rows)[["analysis", "model", "n", "MAE", "MAE_CI95_low", "MAE_CI95_high",
                              "RMSE", "R2", "MedAE", "MaxAE", "MAE_hors_0721"]]
print(metrics.round({"MAE": 1, "MAE_CI95_low": 1, "MAE_CI95_high": 1, "RMSE": 1, "R2": 3,
                     "MedAE": 1, "MaxAE": 1, "MAE_hors_0721": 1}).to_string(index=False))
print("\nMAE_hors_0721 : diagnostic (analyse 17j), moyenne des erreurs sur les 16 autres jours,")
print("le modèle ayant malgré tout été entraîné avec le 21/07 dans les autres tours.")

# %% [markdown]
# ## 2. Différences de MAE entre modèles (appariées, jour par jour)
# diff < 0 : le premier modèle fait moins d'erreur. rel_diff_pct : en % de la MAE du second.
# Pour la règle B contre A : une réduction d'au moins 10 % correspond à rel_diff_pct <= -10.

# %%
PAIRS = [("rf_A", "mean"), ("rf_A", "linear"), ("rf_B", "mean"), ("rf_B", "linear"),
         ("rf_B", "rf_A")]
rows = []
for a in ANALYSES:
    E = wide(main, a, "abs_error")
    boot = boot_store[a]
    for m1, m2 in PAIRS:
        d = E[m1] - E[m2]
        mae1, mae2 = E[m1].mean(), E[m2].mean()
        diff_b = boot[m1] - boot[m2]
        rel_b = (boot[m1] - boot[m2]) / boot[m2] * 100
        rows.append({
            "analysis": a, "comparison": f"{m1} - {m2}", "n_days": len(E),
            "MAE_first": mae1, "MAE_second": mae2, "diff": mae1 - mae2,
            "diff_ci_low": np.percentile(diff_b, 2.5), "diff_ci_high": np.percentile(diff_b, 97.5),
            "rel_diff_pct": (mae1 - mae2) / mae2 * 100,
            "rel_ci_low": np.percentile(rel_b, 2.5), "rel_ci_high": np.percentile(rel_b, 97.5),
            "days_first_better": int((d < 0).sum()), "days_first_worse": int((d > 0).sum()),
            "days_equal": int((d == 0).sum()),
        })
paired = pd.DataFrame(rows)
print(paired.round({"MAE_first": 1, "MAE_second": 1, "diff": 1, "diff_ci_low": 1,
                    "diff_ci_high": 1, "rel_diff_pct": 1, "rel_ci_low": 1,
                    "rel_ci_high": 1}).to_string(index=False))

# %% [markdown]
# ## 3. Stabilité selon la graine aléatoire (robustesse uniquement)
# Les 4 graines supplémentaires ne servent JAMAIS à choisir un modèle : la graine 42 reste
# le résultat principal.

# %%
base = metrics.set_index(["analysis", "model"])["MAE"]
rows = []
for a in ANALYSES:
    n_days = 17 if a == "17j" else 16
    for m in ["rf_A", "rf_B"]:
        for s in SEEDS:
            d = res[(res["analysis"] == a) & (res["model"] == m) & (res["seed"] == s)]
            if len(d) != n_days:
                raise ValueError(f"{a} {m} graine {s} : {len(d)} lignes au lieu de {n_days}")
            e = d["y_pred"].to_numpy() - d["y_true"].to_numpy()
            mae = np.mean(np.abs(e))
            rows.append({"analysis": a, "model": m, "seed": s, "MAE": mae,
                         "RMSE": np.sqrt(np.mean(e ** 2)),
                         "R2": r2_score(d["y_true"], d["y_pred"]),
                         "below_mean": bool(mae < base[(a, "mean")]),
                         "below_linear": bool(mae < base[(a, "linear")])})
seeds_df = pd.DataFrame(rows)
print(seeds_df.round({"MAE": 1, "RMSE": 1, "R2": 3}).to_string(index=False))

summary = (seeds_df.groupby(["analysis", "model"])
           .agg(MAE_min=("MAE", "min"), MAE_max=("MAE", "max"), MAE_std=("MAE", "std"),
                seeds_below_mean=("below_mean", "sum"), seeds_below_linear=("below_linear", "sum"))
           .reset_index())
print("\nRésumé (5 graines) :")
print(summary.round({"MAE_min": 1, "MAE_max": 1, "MAE_std": 1}).to_string(index=False))

# %% [markdown]
# ## 4. Erreurs jour par jour (graine 42) et poids du 21 juillet

# %%
for a in ANALYSES:
    y = wide(main, a, "y_true")["mean"].rename("reel")
    E = wide(main, a, "abs_error").add_prefix("err_")
    print(f"\n=== Analyse {a} : erreur absolue par jour (u.c.) ===")
    print(pd.concat([y, E], axis=1).round(0).to_string())

E17 = wide(main, "17j", "abs_error")
part = E17.loc[HIGH_LEVERAGE_DAY] / E17.sum() * 100
print("\nPart du 21/07 dans la somme des erreurs absolues, analyse 17j (%) :")
print(part.round(1).to_string())

# %% [markdown]
# ## 5. Graphiques

# %%
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e1"
COL = {"mean": "#52514e", "linear": "#85847e", "rf_A": "#2a78d6", "rf_B": "#eb6834"}
MARK = {"mean": "s", "linear": "^", "rf_A": "o", "rf_B": "D"}
SHORT = {"mean": "Moyenne", "linear": "Linéaire", "rf_A": "RF A", "rf_B": "RF B"}
LABEL = {"mean": "Référence : moyenne",
         "linear": "Référence : régression linéaire (T max 24 h)",
         "rf_A": "Random Forest A (4 variables)",
         "rf_B": "Random Forest B (6 variables)"}


def style_axes(ax):
    ax.set_facecolor(SURFACE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def legend_handles():
    return [plt.Line2D([], [], marker=MARK[m], ls="none", color=COL[m], ms=8,
                       markeredgecolor=SURFACE, label=LABEL[m]) for m in MODELS]


# --- Figure A : prédit contre réel
fig, axes = plt.subplots(2, 4, figsize=(15, 7.5), sharex=True, sharey=True, facecolor=SURFACE)
LIM = (800, 4700)
for i, a in enumerate(ANALYSES):
    y = wide(main, a, "y_true")["mean"]
    P = wide(main, a, "y_pred")
    for j, m in enumerate(MODELS):
        ax = axes[i, j]
        style_axes(ax)
        ax.plot(LIM, LIM, ls="--", lw=1, color=INK2, alpha=0.5, zorder=1)
        ax.scatter(y, P[m], s=64, marker=MARK[m], color=COL[m], edgecolors=SURFACE,
                   linewidths=1, zorder=3)
        if HIGH_LEVERAGE_DAY in y.index:
            ax.annotate("21/07", (y[HIGH_LEVERAGE_DAY], P.loc[HIGH_LEVERAGE_DAY, m]),
                        textcoords="offset points", xytext=(-8, 8), ha="right",
                        color=INK2, fontsize=9)
        mae = np.mean(np.abs(P[m] - y))
        ax.text(0.05, 0.92, f"MAE {mae:.0f}", transform=ax.transAxes, color=INK, fontsize=10)
        ax.set_xlim(*LIM)
        ax.set_ylim(*LIM)
        if i == 0:
            ax.set_title(SHORT[m], color=INK, fontsize=11)
        if j == 0:
            ax.set_ylabel(f"Analyse {a}\nprédit (u.c.)", color=INK2)
        if i == 1:
            ax.set_xlabel("réel (u.c.)", color=INK2)
fig.suptitle("Prédiction hors entraînement (leave-one-day-out, graine 42) : "
             "pointillé = prédiction parfaite", color=INK, fontsize=12)
fig.legend(handles=legend_handles(), loc="lower center", ncol=4, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0.05, 1, 0.96))
fig.savefig(DOCS / "06a_predit_vs_reel.png", dpi=130, facecolor=SURFACE)
plt.show()

# --- Figure B : MAE avec intervalle bootstrap
fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True, facecolor=SURFACE)
for ax, a in zip(axes, ANALYSES):
    style_axes(ax)
    ma = metrics[metrics["analysis"] == a].set_index("model")
    for k, m in enumerate(MODELS):
        r = ma.loc[m]
        ax.errorbar(k, r["MAE"], yerr=[[r["MAE"] - r["MAE_CI95_low"]],
                                       [r["MAE_CI95_high"] - r["MAE"]]],
                    fmt=MARK[m], color=COL[m], ms=9, mec=SURFACE, mew=1, capsize=4, lw=1.5)
        ax.text(k + 0.14, r["MAE"], f"{r['MAE']:.0f}", color=INK, fontsize=10, va="center")
    ax.set_xticks(range(len(MODELS)))
    ax.set_xticklabels([SHORT[m] for m in MODELS])
    ax.set_xlim(-0.5, len(MODELS) - 0.4)
    ax.set_title(f"Analyse {a}", color=INK, fontsize=11)
    ax.set_ylim(bottom=0)
axes[0].set_ylabel("MAE hors entraînement (u.c.)", color=INK2)
fig.suptitle("MAE et intervalle bootstrap à 95 % (jours rééchantillonnés)", color=INK, fontsize=12)
fig.legend(handles=legend_handles(), loc="lower center", ncol=2, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0.1, 1, 0.95))
fig.savefig(DOCS / "06b_mae_intervalles.png", dpi=130, facecolor=SURFACE)
plt.show()

# --- Figure C : stabilité selon la graine
fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True, facecolor=SURFACE)
for ax, a in zip(axes, ANALYSES):
    style_axes(ax)
    for m in ("mean", "linear"):
        ax.axhline(base[(a, m)], color=COL[m], ls="--" if m == "mean" else ":", lw=1.5)
    for m in ("rf_A", "rf_B"):
        d = seeds_df[(seeds_df["analysis"] == a) & (seeds_df["model"] == m)].set_index("seed")
        ax.plot(range(len(SEEDS)), [d.loc[s, "MAE"] for s in SEEDS], ls="none",
                marker=MARK[m], color=COL[m], ms=9, mec=SURFACE, mew=1)
    ax.set_xticks(range(len(SEEDS)))
    ax.set_xticklabels([str(s) for s in SEEDS])
    ax.set_xlabel("graine aléatoire (42 = résultat principal)", color=INK2)
    ax.set_title(f"Analyse {a}", color=INK, fontsize=11)
axes[0].set_ylabel("MAE hors entraînement (u.c.)", color=INK2)
fig.suptitle("Stabilité du Random Forest selon la graine (lignes = références)",
             color=INK, fontsize=12)
handles_c = [plt.Line2D([], [], color=COL["mean"], ls="--", lw=1.5, label=LABEL["mean"]),
             plt.Line2D([], [], color=COL["linear"], ls=":", lw=1.5, label=LABEL["linear"])]
handles_c += legend_handles()[2:]
fig.legend(handles=handles_c, loc="lower center", ncol=2, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0.1, 1, 0.95))
fig.savefig(DOCS / "06c_stabilite_graines.png", dpi=130, facecolor=SURFACE)
plt.show()

# %% [markdown]
# ## 6. Sauvegarde des tableaux

# %%
metrics.to_csv(RESULTS / "metrics.csv", index=False)
paired.to_csv(RESULTS / "paired_differences.csv", index=False)
seeds_df.to_csv(RESULTS / "seed_stability.csv", index=False)
print("Écrits dans", RESULTS, ": metrics.csv, paired_differences.csv, seed_stability.csv")
print("Figures dans", DOCS, ": 06a_predit_vs_reel.png, 06b_mae_intervalles.png,",
      "06c_stabilite_graines.png")
print("Aucun verdict n'est appliqué ici : il fait l'objet de l'étape 2.3.")