"""Étape 2.4c : diagnostic de sensibilité du modèle final aux 4 variables d'entrée.

Exécution (depuis la racine du projet, environnement virtuel activé) :
    $env:MPLBACKEND="Agg"
    python -m ml_model.sensitivity

DIAGNOSTIC UNIQUEMENT : il décrit comment le modèle sauvegardé réagit quand UNE variable
varie dans son domaine d'entraînement, les autres étant maintenues. Il ne mesure ni une
performance, ni un effet agronomique ou causal, et il ne modifie ni le modèle ni les
résultats de l'évaluation.

Méthode (partial dependence) :
  * 25 valeurs régulières de [train_min, train_max] pour la variable étudiée ;
  * les trois autres variables prennent, tour à tour, les valeurs de chacun des 17 jours
    d'entraînement ; on moyenne les 17 courbes (courbe moyenne) ;
  * amplitude = max - min de la courbe moyenne (en u.c.) ; on donne aussi l'amplitude
    médiane des 17 courbes individuelles ;
  * robustesse : même calcul avec 4 autres graines (modèles ré-entraînés sur les 17 jours,
    uniquement pour mesurer la stabilité, jamais pour choisir) ;
  * échelle de lecture : l'amplitude est comparée à la MAE hors entraînement du RF A à
    17 jours (lue dans ml_model/results/metrics.csv).

Limites : les variables sont corrélées dans les données (par ex. températures de l'air et
du sol) ; faire varier l'une en gardant les autres crée des combinaisons qui n'ont peut-être
jamais été observées. L'amplitude est donc une indication, pas une mesure d'importance.

Sorties : ml_model/diagnostics/sensitivity_curves.csv, sensitivity_summary.csv,
docs/07_sensibilite.png. Rien n'est écrit dans ml_model/results/ ni ml_model/artifacts/.
"""
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.stats import spearmanr
from sklearn.ensemble import RandomForestRegressor

from ml_model.evaluate import (FEATURES_A, GROUP, MAIN_SEED, RESULTS, RF_PARAMS, ROOT,
                               STABILITY_SEEDS, TARGET, fail, load_table)
from ml_model.predict import Predictor

OUT = ROOT / "ml_model" / "diagnostics"
FIG = ROOT / "docs" / "07_sensibilite.png"
N_GRID = 25


def curves(model, df, feature, grid):
    """Matrice (n_jours, n_grille) : prédiction quand `feature` vaut grid[j] et que les
    autres variables sont celles du jour i."""
    out = np.empty((len(df), len(grid)))
    for j, v in enumerate(grid):
        X = df[FEATURES_A].copy()
        X[feature] = v
        out[:, j] = model.predict(X)
    return out


def summarize(c):
    mean_curve = c.mean(axis=0)
    return mean_curve, float(mean_curve.max() - mean_curve.min()), \
        float(np.median(c.max(axis=1) - c.min(axis=1)))


def main():
    df = load_table()
    p = Predictor()                               # modèle sauvegardé, empreinte vérifiée
    m = pd.read_csv(RESULTS / "metrics.csv")
    row = m[(m["analysis"] == "17j") & (m["model"] == "rf_A")]
    if len(row) != 1:
        fail("metrics.csv : ligne 17j/rf_A absente ou en double.")
    mae = float(row["MAE"].iloc[0])
    y = df[TARGET]
    print(f"Modèle : {p.card['model']['file']} (empreinte vérifiée)")
    print(f"Échelle : MAE hors entraînement du RF A à 17 jours = {mae:.0f} u.c. ; "
          f"écart-type de la cible = {y.std():.0f} u.c.")

    # Contrôle : le modèle rechargé doit reproduire ses prédictions d'entraînement
    ref_pred = p.model.predict(df[FEATURES_A])
    refit = RandomForestRegressor(**RF_PARAMS, random_state=MAIN_SEED).fit(df[FEATURES_A], y)
    if not np.array_equal(ref_pred, refit.predict(df[FEATURES_A])):
        fail("le modèle sauvegardé diffère d'un ré-entraînement à graine 42.")
    print("Contrôle : modèle sauvegardé = ré-entraînement graine 42 : OK")

    other_models = {s: RandomForestRegressor(**RF_PARAMS, random_state=s).fit(df[FEATURES_A], y)
                    for s in STABILITY_SEEDS}

    curve_rows, summary = [], []
    for f in FEATURES_A:
        lo, hi = p.domain[f]
        grid = np.linspace(lo, hi, N_GRID)
        c = curves(p.model, df, f, grid)
        if not np.isfinite(c).all():
            fail(f"prédictions non finies pour {f}.")
        mean_curve, swing, swing_ice = summarize(c)
        seed_swings = [summarize(curves(mod, df, f, grid))[1] for mod in other_models.values()]
        rho = spearmanr(grid, mean_curve).statistic
        for g, v in zip(grid, mean_curve):
            curve_rows.append({"variable": f, "value": g, "pdp_mean": v})
        summary.append({
            "variable": f, "domain_min": lo, "domain_max": hi,
            "swing_uc": swing, "swing_ice_median_uc": swing_ice,
            "swing_seed_min_uc": min(seed_swings), "swing_seed_max_uc": max(seed_swings),
            "spearman_grid_vs_curve": rho, "swing_over_mae": swing / mae,
            "swing_over_target_sd": swing / y.std(),
        })

    s = pd.DataFrame(summary)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(curve_rows).to_csv(OUT / "sensitivity_curves.csv", index=False)
    s.to_csv(OUT / "sensitivity_summary.csv", index=False)

    print("\n=== Amplitude de la courbe moyenne (u.c.) quand une variable parcourt son domaine ===")
    print(f"{'variable':<16}{'amplitude':>10}{'médiane ICE':>13}{'graines 1-4':>16}"
          f"{'Spearman':>10}{'/MAE':>7}")
    for _, r in s.iterrows():
        print(f"{r['variable']:<16}{r['swing_uc']:>10.0f}{r['swing_ice_median_uc']:>13.0f}"
              f"{r['swing_seed_min_uc']:>8.0f}-{r['swing_seed_max_uc']:<7.0f}"
              f"{r['spearman_grid_vs_curve']:>10.2f}{r['swing_over_mae']:>7.2f}")
    print(f"(amplitude/MAE < 1 : la variable fait varier la prédiction moins que l'erreur "
          f"habituelle hors entraînement, {mae:.0f} u.c.)")

    fig, axes = plt.subplots(1, 4, figsize=(15, 3.8), sharey=True)
    for ax, f in zip(axes, FEATURES_A):
        lo, hi = p.domain[f]
        grid = np.linspace(lo, hi, N_GRID)
        c = curves(p.model, df, f, grid)
        for i in range(len(df)):
            ax.plot(grid, c[i], color="0.8", lw=0.8)
        ax.plot(grid, c.mean(axis=0), color="C0", lw=2.2)
        ax.set_xlabel(f)
        ax.set_ylim(y.min() - 100, y.max() + 100)
    axes[0].set_ylabel("volume prédit (u.c.)")
    fig.suptitle("Sensibilité du modèle final (gris : 17 contextes ; bleu : moyenne). "
                 "Diagnostic, pas un effet causal.", fontsize=10)
    fig.tight_layout()
    fig.savefig(FIG, dpi=150)
    plt.close(fig)
    print(f"\nFichiers : {OUT.relative_to(ROOT)}/sensitivity_curves.csv, sensitivity_summary.csv, "
          f"{FIG.relative_to(ROOT)}")
    print("Aucun fichier de ml_model/results/ ni de ml_model/artifacts/ n'a été modifié.")


if __name__ == "__main__":
    main()