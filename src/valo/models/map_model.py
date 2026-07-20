"""Map model: P(team A wins the map) from the antisymmetric features.

Symmetric training: every map is used twice, once from each team's side with every
feature negated and the label flipped. With no intercept (logistic regression) or by
averaging both orientations (gradient boosting), P(A) + P(B) = 1 exactly and the model
cannot learn anything from which team happens to be listed first.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


def _augment(X: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.vstack([X, -X]), np.concatenate([y, 1 - y])


class MapModel:
    def __init__(self, features: list[str], kind: str = "lr", C: float = 0.1, **hgb_params):
        self.features, self.kind, self.C, self.hgb_params = list(features), kind, C, hgb_params
        self.scaler: StandardScaler | None = None
        self.model = None

    def fit(self, df: pd.DataFrame) -> "MapModel":
        X, y = _augment(df[self.features].to_numpy(float), df["y"].to_numpy(int))
        if self.kind == "lr":
            # with_mean=False keeps the features antisymmetric (no shift)
            self.scaler = StandardScaler(with_mean=False).fit(X)
            self.model = LogisticRegression(C=self.C, fit_intercept=False, max_iter=2000)
            self.model.fit(self.scaler.transform(X), y)
        else:
            params = {"max_iter": 200, "learning_rate": 0.05, "max_depth": 3, "min_samples_leaf": 40,
                      "l2_regularization": 1.0, **self.hgb_params}
            self.model = HistGradientBoostingClassifier(**params, random_state=0)
            self.model.fit(X, y)
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        X = df[self.features].to_numpy(float)
        if self.kind == "lr":
            return self.model.predict_proba(self.scaler.transform(X))[:, 1]
        p = self.model.predict_proba(X)[:, 1]
        q = self.model.predict_proba(-X)[:, 1]
        return (p + 1 - q) / 2

    def coefficients(self) -> dict[str, float]:
        """Standardised LR weights: the change in log-odds for a one-SD change in the feature."""
        if self.kind != "lr":
            return {}
        return dict(zip(self.features, self.model.coef_[0]))
