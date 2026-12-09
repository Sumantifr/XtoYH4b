import uproot
import pandas as pd
import xgboost as xgb
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report, roc_auc_score, roc_curve, auc
import seaborn as sns
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.cm as cm
import matplotlib.lines as mlines
import itertools
import matplotlib
import math

import os
import argparse
import getpass

def str2bool(value):
    if isinstance(value, bool):
        return value
    if value.lower() in ("true", "1", "yes", "on"):
        return True
    if value.lower() in ("false", "0", "no", "off"):
        return False
    raise argparse.ArgumentTypeError("Expected True or False")


parser = argparse.ArgumentParser(description="Arguments: YEAR, isDATA")

parser.add_argument('--YEAR', default="2023BPiX", type=str, help="Which era?")
parser.add_argument('--UseWeights', nargs='?', const=True, default=True, type=str2bool, help = "Use event weights?")
parser.add_argument('--ScaleFactor', default=1000, type=int, help = "A common scaling of weights")

parser.add_argument('--BalanceClass', nargs='?', const=True, default=True, type=str2bool, help = "Balance class weights?")
parser.add_argument('--splitfraction', default=0.2, type=float, help = "Fraction of test data")

parser.add_argument('--TrainingScheme', default=0, type=int, help = "Integer for choosing training samples, 0: sum of all samples, 1: high-priority samples, 2: low mass-split samples")

parser.add_argument('--useonemass', nargs='?', const=True, default=False, type=str2bool, help = "Use one signal mass for training?")
parser.add_argument('--target_mX', action='store', default=300, type=int, help = "MX value of signal? relevant on;y if using useonemass")
parser.add_argument('--target_mY', action='store', default=60, type=int, help = "MY value of signal?  relevant only if using useonemass")

parser.add_argument('--usemassfraction', nargs='?', const=True, default=False, type=str2bool, help = "Use cut on mass fraction?")
parser.add_argument('--fraction_low', action='store', default=0.0, type=float, help = "Lower cut-off for mass fraction")
parser.add_argument('--fraction_high', action='store', default=1.0, type=float, help = "Upper cut-off for mass fraction")

parser.add_argument('--nomassparameterization', nargs='?', const=True, default=False, type=str2bool, help = "Don't use signal mass parameterization?")
parser.add_argument('--hybridparameterization', nargs='?', const=True, default=False, type=str2bool, help = "Do use hybrid mass parameterization?")

parser.add_argument('--ntop_features', default=10, type=int, help = "no. of features for feature importance plots")

parser.add_argument('--trainpermass', nargs='?', const=True, default=False,type=str2bool, help="Train one independent BDT per (MX, MY) point")

args = parser.parse_args()
if args.trainpermass and args.useonemass:
    print("--trainpermass and --useonemass cannot be used together, setting trainpermass to False")
    args.trainpermass = False
if args.nomassparameterization and args.hybridparameterization:
    print("Choose at most one mass parameterization option, setting hybridparameterization to False")
    args.hybridparameterization = False
if not 0 < args.splitfraction < 1:
    parser.error("--splitfraction must be between 0 and 1")
if args.trainpermass and args.usemassfraction:
    args.usemassfraction=False
if args.useonemass and args.usemassfraction:
    args.usemassfraction=False

def mass_frac(mX, mY, mH, low=None, high=None, return_mask=True):

    lam = (mX**2 - (mY + mH)**2) * (mX**2 - (mY - mH)**2)
    pstar = np.sqrt(lam) / (2 * mX)
    frac = pstar / (np.minimum(mY,mH))

    if return_mask:
        if low is None or high is None:
            raise ValueError("Need both `low` and `high` when return_mask=True")
        mask = (frac >= low) & (frac < high) & (mX<=2000)
        return mask
    else:
        return frac

def plot_bdt_hist(scores, weights, mask, label, color, linestyle="solid"):
    """Utility to draw one BDT histogram."""
    sel_weights = weights[mask]
    norm_weights = sel_weights / np.sum(sel_weights) if np.sum(sel_weights) > 0 else sel_weights
    plt.hist(
        scores[mask],
        bins=50,
        range=(0, 1),
        weights=norm_weights,
        histtype='step',
        linewidth=1.5,
        label=label,
        color=color,
        linestyle=linestyle
    )

#base_path = "/data/dust/user/chatterj/XToYHTo4b/SmallNtuples/Histograms/"+args.YEAR+"/"
base_path = "/data/dust/group/cms/higgs-bb-desy/XToYHTo4b/SmallNtuples/Histograms/"+args.YEAR+"/"

#plot_path =  "../Plotter/Pairing_plots/BDT/"+args.YEAR+"/May2026/"
#model_dir = "Models/"+args.YEAR+"/May2026/"

#make the output path more generic 
username = getpass.getuser()
model_dir = "/data/dust/user/"+username+"/XToYHTo4b/Pairing/Models/"+args.YEAR+"/"
plot_path = "/data/dust/user/"+username+"/XToYHTo4b/Pairing/Plots/"+args.YEAR+"/"

if args.TrainingScheme == 1:
    input_file = base_path + "Tree_NMSSM_XtoYHto4B_HighPriority_TuneCP5_13p6TeV_madgraph-pythia8.root"
    plot_dir = plot_path + "HighPriority/"
    model_dir += "HighPriority/"
elif args.TrainingScheme == 2:
    input_file = base_path + "Tree_NMSSM_XtoYHto4B_LowMassSplit_TuneCP5_13p6TeV_madgraph-pythia8.root"
    plot_dir = plot_path + "LowMassSplit/"
    model_dir += "LowMassSplit/"
else:
    input_file = base_path + "Tree_NMSSM_XtoYHto4B_AllSummed_TuneCP5_13p6TeV_madgraph-pythia8.root"
    plot_dir = plot_path + "AllSummed/"
    model_dir += "AllSummed/"
   
if args.usemassfraction:
    plot_dir += "Minimum_Mass_Fraction/"
    model_dir += "Minimum_Mass_Fraction/"

if args.nomassparameterization:
    plot_dir += "NoMassParameterization/"
    model_dir +="NoMassParameterization/"
elif args.hybridparameterization:
    plot_dir += "HybridParameterization/"
    model_dir += "HybridParameterization/"

if args.usemassfraction:
    str_lowmass = f"{args.fraction_low:.2f}".replace(".", "p")
    str_highmass = f"{args.fraction_high:.2f}".replace(".", "p")
    plot_dir += "MassSplit_"+str_lowmass+"_"+str_highmass
    model_dir += "MassSplit_"+str_lowmass+"_"+str_highmass

# Keep separate outputs for combined, standalone and per-mass trainings.
if args.trainpermass or args.useonemass:
    mode_dir = "PerMassPoint" if args.trainpermass else "Standalone"
    plot_dir = os.path.join(plot_dir, mode_dir)
    model_dir = os.path.join(model_dir, mode_dir)

#tree and branches

tree_name = "Tree_Pairing"
label_name = "combination_label"
weight_name = "event_weight_value"
if args.BalanceClass:
    weight_name = "event_weight_scaled"

#input features

features = [
    "DR_b1b2_H1",
    "DEta_b1b2_H1",
    "DPhi_b1b2_H1",
    "pT_ratio_b1b2_H1",
    "charge_kappa_0p3_product_b1b2_H1",
    "charge_kappa_0p3_sum_b1b2_H1",
    "angle_theta_H1",
    #"mass_H1",
    
    "DR_b1b2_H2",
    "DEta_b1b2_H2",
    "DPhi_b1b2_H2",
    "pT_ratio_b1b2_H2",
    "charge_kappa_0p3_product_b1b2_H2",
    "charge_kappa_0p3_sum_b1b2_H2",
    "angle_theta_H2",
    #"mass_H2",

    "mass_H1H2",

    "pT_ratio_H1H2",
    "DR_H1H2",
    "DEta_H1H2",
    "DPhi_H1H2",

    "MX",
    "MY",
]

if args.nomassparameterization:
    features.remove("MX")
    features.remove("MY")
    features.remove("mass_H1H2")
elif args.hybridparameterization:
    features.remove("MX")
else:
    #features.remove("mass_H1")
    #features.remove("mass_H2")
    features.remove("mass_H1H2")

#####-------------#####
###   prepare data  ###
#####-------------#####

# Always read MX and MY for selection/grouping, even if not BDT inputs.
# dict.fromkeys removes duplicates while preserving branch order.
branches = list(dict.fromkeys(features + ["MX", "MY", label_name, weight_name]))


def load_data():
    with uproot.open(f"{input_file}:{tree_name}") as tree:
        data = tree.arrays(branches, library="pd")
    data[weight_name] *= args.ScaleFactor
    data.dropna(inplace=True)
    if args.usemassfraction:
        mass_mask = mass_frac(data["MX"], data["MY"], 125.,
                              args.fraction_low, args.fraction_high)
        data = data[mass_mask].copy()
    return data

class InsufficientDataError(ValueError):
    """A mass point cannot provide both classes in train and test."""

def train_bdt(data, features, model_dir, plot_dir, mass_point=None):
    """Train a fresh BDT and make the original diagnostic plots."""
    
    features = list(features)
    
    if mass_point is not None:
        features = [f for f in features if f not in ("MX", "MY")]
        MX, MY = mass_point
        model_name = f"bdt_model_MX_{int(MX)}_MY_{int(MY)}.json"
    else:
        model_name = "bdt_model.json"

    X_all = data[features]
    y_all = data[label_name]
    
    # Unit weights allow the same plots to work in unweighted mode.
    weights = (data[weight_name] if args.UseWeights else pd.Series(1.0, index=data.index))

    if set(y_all.unique()) != {0, 1} or y_all.value_counts().min() < 2:
        raise InsufficientDataError("Need at least two rows of each class")
    try:
        X_train, X_test, y_train, y_test, w_train, w_test = train_test_split(
            X_all, y_all, weights, test_size=args.splitfraction,
            stratify=y_all, random_state=42)
    except ValueError as exc:
        raise InsufficientDataError(str(exc)) from exc
    
    if y_train.nunique() != 2 or y_test.nunique() != 2:
        raise InsufficientDataError("Both train and test must contain both classes")
    
    if args.UseWeights:
        for labels, ws in ((y_train, w_train), (y_test, w_test)):
            if not np.isfinite(ws).all() or (ws < 0).any():
                raise ValueError("XGBoost/weighted ROC requires finite nonnegative weights")
            if any(ws[labels == c].sum() <= 0 for c in (0, 1)):
                raise InsufficientDataError("A class has zero total weight in train or test")

    os.makedirs(plot_dir, exist_ok=True)
    os.makedirs(model_dir, exist_ok=True)
    print("Plots will be saved in", plot_dir)
    print("Model will be saved in", model_dir)

    ##### Core of ML is only here ######

    #construct classifier model (BDT)

    model = xgb.XGBClassifier(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.1,
        subsample=0.8,
        colsample_bytree=0.8,
        #use_label_encoder=False,
        eval_metric="logloss"
    )

    #training

    if args.UseWeights:
        model.fit(X_train, y_train, sample_weight=w_train)
    else:
        model.fit(X_train, y_train)

    #save the trained model
    model.save_model(os.path.join(model_dir, model_name))

    #prediction for test events

    y_pred = model.predict(X_test)
    y_score = model.predict_proba(X_test)[:, 1]

    #from scipy.stats import pearsonr
    #corr, _ = pearsonr(model.predict(X_test), dijet_mass_val)

    print("Classification Report:")
    print(classification_report(y_test, y_pred))

    test_auc = roc_auc_score(y_test, y_score,
                             sample_weight=w_test if args.UseWeights else None)
    print("ROC AUC Score:", test_auc)

    #Done with train/test!

    ######---------------------#####
    #         Make plots           #
    ######--------------------######

    #Plot feature importance

    #RAW values of importance scores

    if model.get_booster().get_score(importance_type="gain"):
        xgb.plot_importance(model, importance_type="gain", max_num_features=args.ntop_features)
        plt.tight_layout()
        plt.savefig(os.path.join(plot_dir, "Feature_Importance_RAW.png"))
        plt.close()
    else:
        print("No splits in model; skipping raw feature importance plot")

    #Normalized values of importance scores

    importance_dict = model.get_booster().get_score(importance_type='gain')
    total_gain = sum(importance_dict.values())
    normalized_importance = {
        k: v / total_gain for k, v in importance_dict.items()
    }
    sorted_importance = dict(sorted(normalized_importance.items(), key=lambda item: item[1], reverse=True))

    top_k = args.ntop_features
    top_features = list(sorted_importance.keys())[:top_k]
    top_values = [sorted_importance[k] for k in top_features]

    plt.figure(figsize=(10, 6))
    plt.barh(top_features[::-1], top_values[::-1])  # reversed for top-down
    plt.xlabel("Normalized Gain")
    plt.title(f"Normalized Feature Importance (Top {top_k})")
    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "Feature_Importance_Normalized.png"), dpi=300)
    plt.close()

    #Plot BDT scores for test & train datasets

    bdt_score_train = model.predict_proba(X_train)[:, 1]
    bdt_score_test  = model.predict_proba(X_test)[:, 1]   #same as y_score

    plt.figure(figsize=(8, 6))

    # Signal
    plot_bdt_hist(bdt_score_train, np.array(w_train), y_train == 1, "Signal (train)", "r")
    plot_bdt_hist(bdt_score_test, np.array(w_test), y_test == 1, "Signal (test)", "r", linestyle="dashed")
    # Background
    plot_bdt_hist(bdt_score_train, np.array(w_train), y_train == 0, "Background (train)", "b")
    plot_bdt_hist(bdt_score_test, np.array(w_test), y_test == 0, "Background (test)", "b", linestyle="dashed")

    plt.xlabel("BDT Score")
    plt.ylabel("Normalized entries")
    plt.yscale("log")
    plt.legend(loc="best", fontsize=10)
    plt.title("BDT Score Distribution")
    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "BDT_Score_Distribution.png"), dpi=300)
    plt.close()

    #Plot ROC curve

    if args.UseWeights:
        fpr, tpr, _ = roc_curve(y_test, y_score, sample_weight=w_test)
    else:
        fpr, tpr, _ = roc_curve(y_test, y_score)
    roc_auc = auc(fpr, tpr)

    plt.figure(figsize=(8, 6))
    plt.plot(fpr, tpr, color='blue', lw=2, label=f'ROC curve (AUC = {roc_auc:.3f})')
    plt.plot([0, 1], [0, 1], color='gray', lw=1, linestyle='--', label='Random')
    plt.xlabel('False Positive Rate',size=12)
    plt.ylabel('True Positive Rate',size=12)
    plt.title('Receiver Operating Characteristic (ROC)')
    plt.legend(loc='lower right')
    plt.grid(True)
    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "ROC_Curve.png"), dpi=300)
    plt.close()

    # Correlation of the actual BDT input features
    # Compute correlation matrix
    corr_matrix = data[features].corr()

    # Plot correlation matrix
    plt.figure(figsize=(12, 10))
    sns.heatmap(corr_matrix, annot=False, cmap='coolwarm', vmin=-1, vmax=1, square=True, cbar_kws={"shrink": 0.75})
    plt.title("Feature Correlation Matrix")
    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "Feature_Correlation_Matrix.png"), dpi=300)
    plt.close()

    # Save the metrics for the per-mass summary.
    result = {
        "n_rows": len(data),
        "n_correct": int((y_all == 1).sum()),
        "n_incorrect": int((y_all == 0).sum()),
        "n_train": len(X_train),
        "n_test": len(X_test),
        "roc_auc": float(test_auc),
        "model_file": os.path.join(model_dir, model_name),
        "status": "ok",
    }

    # Standalone BDTs only need the diagnostics for their own mass point.
    if mass_point is not None:
        return result

    # ROC curves per mass point for the combined model.
    # Keep features untouched and attach metadata to a separate DataFrame.
    test_df = data.loc[X_test.index, ["MX", "MY"]].copy()
    test_df["y_true"] = y_test.to_numpy()
    test_df["y_score"] = y_score
    test_df[weight_name] = w_test.to_numpy()

    mass_points = sorted(test_df[["MX", "MY"]].drop_duplicates().values.tolist())
    legend_colors = matplotlib.colormaps['tab20'].colors + matplotlib.colormaps['tab20b'].colors
    legend_linestyles = ['-', '--', '-.', ':']
    unique_MX = sorted(test_df["MX"].unique())
    unique_MY = sorted(test_df["MY"].unique())
    color_map = {MX: legend_colors[i % len(legend_colors)] for i, MX in enumerate(unique_MX)}
    linestyle_map = {MY: ls for MY, ls in zip(unique_MY, itertools.cycle(legend_linestyles))}

    plt.figure(figsize=(12, 9))
    for MX, MY in mass_points:
        subset = test_df[(test_df["MX"] == MX) & (test_df["MY"] == MY)]
        if subset["y_true"].nunique() < 2:
            continue
        if args.UseWeights and any(subset.loc[subset["y_true"] == c, weight_name].sum() <= 0 for c in (0, 1)):
            continue
        fpr, tpr, _ = roc_curve(subset["y_true"], subset["y_score"],
                               sample_weight=subset[weight_name] if args.UseWeights else None)
        roc_auc = auc(fpr, tpr)
        label = f"MX={int(MX)} GeV, MY={int(MY)} GeV (AUC={roc_auc:.3f})"
        plt.plot(fpr, tpr, color=color_map[MX], linestyle=linestyle_map[MY], lw=2, label=label)

    # Add reference diagonal
    plt.plot([0, 1], [0, 1], color="gray", linestyle="--", label="Random")

    plt.xlabel("False Positive Rate",size=16)
    plt.ylabel("True Positive Rate",size=16)
    plt.title("ROC Curves for Multiple (MX, MY) Signal Points")
    plt.grid(True)

    # Extract legend handles and labels
    ax = plt.gca()
    handles, labels = ax.get_legend_handles_labels()

    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "roc_curve_MX_MY.png"), dpi=300)
    plt.close()

    # Separate plot for legend
    max_rows = 50
    ncol = max(1, math.ceil(len(labels) / max_rows))
    nrow = math.ceil(len(labels) / ncol)

    fig_legend = plt.figure(
        figsize=(4.5 * ncol, 0.3 * nrow + 0.5)
    )

    fig_legend.legend(
        handles,
        labels,
        loc="center",
        ncol=ncol,
        fontsize=10,
        frameon=False,
        handlelength=2.5,
        handleheight=1.2,
        columnspacing=1.5,
        labelspacing=0.5
    )

    fig_legend.savefig(
        os.path.join(plot_dir, "roc_curve_MX_MY_legend.png"),
        dpi=300,
        bbox_inches="tight",
        pad_inches=0.2
    )

    plt.close(fig_legend)

    # Preserve the original SIC plot for combined, fully parameterized training.
    if args.nomassparameterization or args.hybridparameterization:
        return result

    #SIC plotter

    signal_mask = (y_test == 1)
    background_mask = (y_test == 0)

    # Sort scores to evaluate SIC at different thresholds
    thresholds = np.linspace(0, 1, 1000)
    sic = []

    for thr in thresholds:
        # Apply threshold cut
        sig_eff = np.sum(w_test[signal_mask][y_score[signal_mask] > thr]) / np.sum(w_test[signal_mask])
        bkg_eff = np.sum(w_test[background_mask][y_score[background_mask] > thr]) / np.sum(w_test[background_mask])

        if bkg_eff > 0:
            sic.append(sig_eff / np.sqrt(bkg_eff))
        else:
            sic.append(0)

    sic = np.array(sic)

    # Find maximum SIC
    max_idx = np.argmax(sic)
    print(f"Maximum SIC: {sic[max_idx]:.3f} at threshold {thresholds[max_idx]:.3f}")

    # Plot SIC curve
    plt.figure(figsize=(8,6))
    plt.plot(thresholds, sic, label='SIC curve')
    plt.axvline(thresholds[max_idx], color='r', linestyle='--', label=f'Max SIC = {sic[max_idx]:.2f} at score={thresholds[max_idx]:.2f}')
    plt.xlabel('BDT score threshold')
    plt.ylabel('Significance Improvement (SIC)')
    plt.title('SIC Curve')
    plt.legend()
    plt.grid(True)
    plt.savefig(os.path.join(plot_dir, "SIC_Curve.png"), dpi=300)
    plt.close()

    return result

def main():
    data = load_data()
    if data.empty:
        raise ValueError("No rows remain after data preparation")

    if args.trainpermass:
        # Group only actual mass pairs, after any mass-fraction selection.
        mass_groups = data.groupby(["MX", "MY"], sort=True)
        results = []
        os.makedirs(plot_dir, exist_ok=True)
        summary_file = os.path.join(plot_dir, "Training_Summary.csv")
        
        for i, ((MX, MY), signal_data) in enumerate(mass_groups, start=1):
            print(f"\n[{i}/{mass_groups.ngroups}] Training MX={MX}, MY={MY}")
            mass_name = f"MX_{int(MX)}_MY_{int(MY)}"
            try:
                result = train_bdt(
                    signal_data, features,
                    os.path.join(model_dir, mass_name),
                    os.path.join(plot_dir, mass_name),
                    mass_point=(MX, MY))
            except InsufficientDataError as exc:
                print(f"Skipping {mass_name}: {exc}")
                result = {"n_rows": len(signal_data),
                          "n_correct": int((signal_data[label_name] == 1).sum()),
                          "n_incorrect": int((signal_data[label_name] == 0).sum()),
                          "roc_auc": np.nan, "status": "skipped", "reason": str(exc)}
            results.append({"MX": MX, "MY": MY, **result})
            
            # Update incrementally so completed results survive an interrupted job.
            pd.DataFrame(results).to_csv(summary_file, index=False)
        
        print(f"\nCompleted {sum(r['status'] == 'ok' for r in results)} / {len(results)} trainings")
        print("Training summary:", summary_file)
        if not any(r['status'] == 'ok' for r in results):
            raise RuntimeError("No mass point could be trained")

    elif args.useonemass:
        MX, MY = args.target_mX, args.target_mY
        signal_data = data[(data["MX"] == MX) & (data["MY"] == MY)]
        mass_name = f"MX_{MX}_MY_{MY}"
        train_bdt(signal_data, features,
                  os.path.join(model_dir, mass_name),
                  os.path.join(plot_dir, mass_name), mass_point=(MX, MY))

    else:
        # Original combined training (full, no-mass or hybrid parameterization).
        train_bdt(data, features, model_dir, plot_dir)


if __name__ == "__main__":
    main()
