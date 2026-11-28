"""Training, holdout evaluation, calibration, and prediction persistence."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import calibration_curve
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import TimeSeriesSplit
from sqlalchemy import select
from xgboost import XGBClassifier

from nexus.core.settings import PROJECT_ROOT, Settings
from nexus.quant.backtest import event_study
from nexus.quant.dataset import (
    FEATURE_COLUMNS,
    HORIZON_CANDLES,
    build_dataset,
    dataset_version,
)
from nexus.storage.db import Database
from nexus.storage.models import (
    DirectionalModelRun,
    DirectionalPrediction,
    ModelRun,
    Prediction,
)

logger = logging.getLogger(__name__)

MODEL_TYPE = "xgboost"
THRESHOLD = 0.55
RANDOM_STATE = 42


def _classifier(n_estimators: int = 300) -> XGBClassifier:
    return XGBClassifier(
        n_estimators=n_estimators,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        min_child_weight=5,
        reg_alpha=0.1,
        reg_lambda=1.0,
        objective="binary:logistic",
        eval_metric="logloss",
        n_jobs=4,
        random_state=RANDOM_STATE,
        tree_method="hist",
    )


def _metrics(y_true: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    predictions = (probabilities >= THRESHOLD).astype(int)
    result: dict[str, Any] = {
        "rows": int(len(y_true)),
        "positive_rate": float(np.mean(y_true)) if len(y_true) else 0.0,
        "accuracy": float(accuracy_score(y_true, predictions)) if len(y_true) else 0.0,
        "precision": float(precision_score(y_true, predictions, zero_division=0)),
        "recall": float(recall_score(y_true, predictions, zero_division=0)),
        "brier": float(brier_score_loss(y_true, probabilities)) if len(y_true) else 0.0,
        "log_loss": float(log_loss(y_true, probabilities, labels=[0, 1]))
        if len(np.unique(y_true)) > 1
        else 0.0,
    }
    try:
        result["roc_auc"] = (
            float(roc_auc_score(y_true, probabilities)) if len(np.unique(y_true)) > 1 else 0.0
        )
    except ValueError:
        result["roc_auc"] = 0.0
    return result


def _walk_forward(data: pd.DataFrame) -> dict[str, Any]:
    """Expanding-window chronological evaluation (no random shuffling)."""
    splits = TimeSeriesSplit(n_splits=3)
    folds: list[dict[str, Any]] = []
    for fold, (train_idx, test_idx) in enumerate(splits.split(data), start=1):
        train = data.iloc[train_idx]
        test = data.iloc[test_idx]
        if train["label"].nunique() < 2 or len(test) < 50:
            continue
        model = _classifier(n_estimators=150)
        model.fit(train[FEATURE_COLUMNS], train["label"], verbose=False)
        probabilities = model.predict_proba(test[FEATURE_COLUMNS])[:, 1]
        fold_metrics = _metrics(test["label"].to_numpy(), probabilities)
        fold_metrics["fold"] = fold
        fold_metrics["train_rows"] = int(len(train))
        fold_metrics["test_rows"] = int(len(test))
        folds.append(fold_metrics)
    if not folds:
        return {"folds": [], "mean_roc_auc": 0.0, "mean_brier": 0.0}
    return {
        "folds": folds,
        "mean_roc_auc": float(np.mean([fold["roc_auc"] for fold in folds])),
        "mean_brier": float(np.mean([fold["brier"] for fold in folds])),
    }


def _calibration(y_true: np.ndarray, probabilities: np.ndarray) -> list[dict[str, float]]:
    if len(np.unique(y_true)) < 2:
        return []
    fraction, mean_predicted = calibration_curve(y_true, probabilities, n_bins=10)
    return [
        {"mean_predicted": float(pred), "fraction_positive": float(frac)}
        for pred, frac in zip(mean_predicted, fraction, strict=False)
    ]


def train_and_predict(
    settings: Settings,
    database: Database,
    *,
    horizon: int = HORIZON_CANDLES,
    threshold: float = THRESHOLD,
) -> dict[str, Any]:
    data = build_dataset(settings, database, horizon=horizon)
    version = f"xgb-{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
    split = int(len(data) * 0.8)
    if split < 1000 or len(data) - split < 200:
        raise RuntimeError(f"Not enough rows for a holdout: {len(data)}")
    train, test = data.iloc[:split], data.iloc[split:]

    eval_model = _classifier(n_estimators=300)
    eval_model.fit(train[FEATURE_COLUMNS], train["label"], verbose=False)
    probabilities = eval_model.predict_proba(test[FEATURE_COLUMNS])[:, 1]
    metrics = _metrics(test["label"].to_numpy(), probabilities)
    metrics["holdout_start"] = test["open_time"].min().isoformat()
    metrics["holdout_end"] = test["open_time"].max().isoformat()
    metrics["threshold"] = threshold
    backtest = event_study(
        test,
        probabilities,
        settings,
        threshold=threshold,
        horizon=horizon,
    )
    metrics["backtest"] = backtest

    walk_forward = _walk_forward(data)
    calibration = _calibration(test["label"].to_numpy(), probabilities)

    final_model = _classifier(n_estimators=300)
    final_model.fit(data[FEATURE_COLUMNS], data["label"], verbose=False)
    importances = sorted(
        (
            {"feature": feature, "importance": float(importance)}
            for feature, importance in zip(
                FEATURE_COLUMNS, final_model.feature_importances_, strict=False
            )
        ),
        key=lambda item: item["importance"],
        reverse=True,
    )

    artifact_dir = PROJECT_ROOT / "artifacts" / "models"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / f"{version}.joblib"
    joblib.dump(
        {
            "model": final_model,
            "features": FEATURE_COLUMNS,
            "threshold": threshold,
            "version": version,
        },
        artifact_path,
    )

    latest = data.sort_values("open_time").groupby("asset", as_index=False).tail(1)
    latest_probabilities = final_model.predict_proba(latest[FEATURE_COLUMNS])[:, 1]
    predicted_at = datetime.now(UTC)

    with database.session() as session:
        session.add(
            ModelRun(
                model_version=version,
                dataset_version=dataset_version(data, horizon),
                model_type=MODEL_TYPE,
                horizon_candles=horizon,
                train_rows=int(len(train)),
                test_rows=int(len(test)),
                threshold=threshold,
                metrics_json=json.dumps(
                    {
                        "holdout": metrics,
                        "walk_forward": walk_forward,
                        "feature_importance": importances[:15],
                    }
                ),
                calibration_json=json.dumps(calibration),
                feature_list_json=json.dumps(FEATURE_COLUMNS),
                artifact_path=str(artifact_path),
            )
        )
        for row, probability in zip(
            latest.itertuples(index=False), latest_probabilities, strict=False
        ):
            session.add(
                Prediction(
                    model_version=version,
                    asset=row.asset,
                    timeframe="1h",
                    horizon=f"{horizon} candles",
                    probability=float(probability),
                    side="long" if float(probability) >= threshold else "neutral",
                    threshold=threshold,
                    feature_timestamp=row.open_time,
                    predicted_at=predicted_at,
                )
            )
    logger.info(
        "Model %s trained: holdout AUC %.3f, Brier %.3f, rows %d",
        version,
        metrics["roc_auc"],
        metrics["brier"],
        len(data),
    )
    return {
        "model_version": version,
        "artifact_path": str(artifact_path),
        "rows": len(data),
        "holdout": metrics,
        "walk_forward": walk_forward,
        "predictions": len(latest),
    }


def latest_predictions(database: Database) -> dict[str, Any]:
    from sqlalchemy import select

    with database.session() as session:
        run = session.scalars(
            select(ModelRun).order_by(ModelRun.created_at.desc()).limit(1)
        ).first()
        if run is None:
            return {"model": None, "rows": []}
        rows = session.scalars(
            select(Prediction)
            .where(Prediction.model_version == run.model_version)
            .order_by(Prediction.probability.desc())
        ).all()
        metrics = json.loads(run.metrics_json) if run.metrics_json else {}
        calibration = json.loads(run.calibration_json) if run.calibration_json else []
        features = json.loads(run.feature_list_json) if run.feature_list_json else []
        return {
            "model": {
                "version": run.model_version,
                "dataset_version": run.dataset_version,
                "model_type": run.model_type,
                "horizon_candles": run.horizon_candles,
                "threshold": run.threshold,
                "train_rows": run.train_rows,
                "test_rows": run.test_rows,
                "metrics": metrics,
                "calibration": calibration,
                "features": features,
                "feature_count": len(features),
                "created_at": run.created_at.isoformat()
                if hasattr(run.created_at, "isoformat")
                else str(run.created_at),
            },
            "rows": [
                {
                    "asset": row.asset,
                    "timeframe": row.timeframe,
                    "horizon": row.horizon,
                    "probability": row.probability,
                    "side": row.side,
                    "threshold": row.threshold,
                    "feature_timestamp": row.feature_timestamp.isoformat()
                    if hasattr(row.feature_timestamp, "isoformat")
                    else str(row.feature_timestamp),
                    "predicted_at": row.predicted_at.isoformat()
                    if hasattr(row.predicted_at, "isoformat")
                    else str(row.predicted_at),
                }
                for row in rows
            ],
        }


def _directional_classifier() -> XGBClassifier:
    return XGBClassifier(
        n_estimators=220,
        max_depth=4,
        learning_rate=0.06,
        subsample=0.8,
        colsample_bytree=0.8,
        min_child_weight=8,
        reg_alpha=0.15,
        reg_lambda=1.2,
        objective="multi:softprob",
        num_class=3,
        eval_metric="mlogloss",
        n_jobs=4,
        random_state=RANDOM_STATE,
        tree_method="hist",
    )


def train_directional(
    settings: Settings,
    database: Database,
    *,
    horizon: int = 15,
    min_barrier: float = 0.003,
) -> dict[str, Any]:
    from sklearn.metrics import accuracy_score, log_loss, precision_score, recall_score

    from nexus.quant.dataset import build_directional_dataset

    data = build_directional_dataset(
        settings, database, timeframe="1m", horizon=horizon, candle_limit=30_000
    )
    if len(data) < 20_000:
        raise RuntimeError(f"Not enough 1m rows for directional training: {len(data)}")
    split = int(len(data) * 0.75)
    train, test = data.iloc[:split], data.iloc[split:]
    if train["direction_label"].nunique() < 3 or len(test) < 1000:
        raise RuntimeError("Directional dataset does not contain all three classes")
    model = _directional_classifier()
    model.fit(train[FEATURE_COLUMNS], train["direction_label"], verbose=False)
    probabilities = model.predict_proba(test[FEATURE_COLUMNS])
    predicted = probabilities.argmax(axis=1)
    version = f"dir-{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
    artifact_dir = PROJECT_ROOT / "artifacts" / "models"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    holdout = test[
        [
            "open_time",
            "asset",
            "symbol",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "atr_pct",
            "technical_score",
            "trend_regime",
            "direction_label",
        ]
    ].copy()
    holdout["p_short"] = probabilities[:, 0]
    holdout["p_neutral"] = probabilities[:, 1]
    holdout["p_long"] = probabilities[:, 2]
    holdout_path = artifact_dir / f"{version}-holdout.parquet"
    holdout.to_parquet(holdout_path, index=False, compression="zstd")
    metrics = {
        "rows": int(len(data)),
        "train_rows": int(len(train)),
        "test_rows": int(len(test)),
        "accuracy": float(accuracy_score(test["direction_label"], predicted)),
        "log_loss": float(log_loss(test["direction_label"], probabilities, labels=[0, 1, 2])),
        "class_counts": {
            str(key): int(value) for key, value in data["direction_label"].value_counts().items()
        },
        "precision": {
            "short": float(
                precision_score(
                    test["direction_label"], predicted, labels=[0], average="macro", zero_division=0
                )
            ),
            "neutral": float(
                precision_score(
                    test["direction_label"], predicted, labels=[1], average="macro", zero_division=0
                )
            ),
            "long": float(
                precision_score(
                    test["direction_label"], predicted, labels=[2], average="macro", zero_division=0
                )
            ),
        },
        "recall": {
            "short": float(
                recall_score(
                    test["direction_label"], predicted, labels=[0], average="macro", zero_division=0
                )
            ),
            "neutral": float(
                recall_score(
                    test["direction_label"], predicted, labels=[1], average="macro", zero_division=0
                )
            ),
            "long": float(
                recall_score(
                    test["direction_label"], predicted, labels=[2], average="macro", zero_division=0
                )
            ),
        },
        "holdout_start": test["open_time"].min().isoformat(),
        "holdout_end": test["open_time"].max().isoformat(),
        "holdout_path": str(holdout_path),
        "horizon_candles": horizon,
        "min_barrier": min_barrier,
    }
    artifact_path = artifact_dir / f"{version}.joblib"
    joblib.dump(
        {
            "model": model,
            "features": FEATURE_COLUMNS,
            "version": version,
            "horizon": horizon,
        },
        artifact_path,
    )

    latest = data.sort_values("open_time").groupby("asset", as_index=False).tail(1)
    latest_probs = model.predict_proba(latest[FEATURE_COLUMNS])
    predicted_at = datetime.now(UTC)
    with database.session() as session:
        session.add(
            DirectionalModelRun(
                model_version=version,
                dataset_version=f"directional-1m-{horizon}c-{len(data)}",
                horizon_candles=horizon,
                barrier_pct=min_barrier,
                train_rows=len(train),
                test_rows=len(test),
                metrics_json=json.dumps(metrics),
                calibration_json=json.dumps([]),
                feature_list_json=json.dumps(FEATURE_COLUMNS),
                artifact_path=str(artifact_path),
            )
        )
        for row, probs in zip(latest.itertuples(index=False), latest_probs, strict=False):
            p_short, p_neutral, p_long = (float(value) for value in probs)
            direction = (
                "long"
                if p_long >= max(p_short, p_neutral) and p_long >= 0.4
                else "short"
                if p_short >= max(p_neutral, p_long) and p_short >= 0.4
                else "neutral"
            )
            session.add(
                DirectionalPrediction(
                    model_version=version,
                    asset=row.asset,
                    p_long=p_long,
                    p_short=p_short,
                    p_neutral=p_neutral,
                    direction=direction,
                    confidence=max(p_long, p_short, p_neutral),
                    feature_timestamp=row.open_time,
                    predicted_at=predicted_at,
                )
            )
    logger.info(
        "Directional model %s trained: acc %.3f, logloss %.3f",
        version,
        metrics["accuracy"],
        metrics["log_loss"],
    )
    return {"model_version": version, "artifact_path": str(artifact_path), **metrics}


def latest_directional_predictions(database: Database) -> dict[str, Any]:
    with database.session() as session:
        run = session.scalars(
            select(DirectionalModelRun).order_by(DirectionalModelRun.created_at.desc()).limit(1)
        ).first()
        if run is None:
            return {"model": None, "rows": []}
        rows = session.scalars(
            select(DirectionalPrediction)
            .where(DirectionalPrediction.model_version == run.model_version)
            .order_by(DirectionalPrediction.p_long.desc())
        ).all()
        return {
            "model": {
                "version": run.model_version,
                "dataset_version": run.dataset_version,
                "horizon_candles": run.horizon_candles,
                "barrier_pct": run.barrier_pct,
                "train_rows": run.train_rows,
                "test_rows": run.test_rows,
                "metrics": json.loads(run.metrics_json) if run.metrics_json else {},
                "created_at": run.created_at.isoformat(),
            },
            "rows": [
                {
                    "asset": row.asset,
                    "p_long": row.p_long,
                    "p_short": row.p_short,
                    "p_neutral": row.p_neutral,
                    "direction": row.direction,
                    "confidence": row.confidence,
                    "feature_timestamp": row.feature_timestamp.isoformat(),
                    "predicted_at": row.predicted_at.isoformat(),
                }
                for row in rows
            ],
        }
