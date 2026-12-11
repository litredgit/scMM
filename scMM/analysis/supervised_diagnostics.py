"""Native fitted-model summaries and training-only grouped permutation."""
# ruff: noqa: RUF001

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from sklearn.base import clone
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedKFold


def native_effects(estimator):
    """Return parameters in the estimator's own feature and output space."""
    if hasattr(estimator, "feature_importances_"):
        return np.asarray(estimator.feature_importances_, dtype=float)[
            None, :
        ], "Impurity importance"
    if hasattr(estimator, "model_") and hasattr(estimator.model_, "x_loadings_"):
        return np.asarray(estimator.model_.x_loadings_, dtype=float).T, "PLS X loading"
    if hasattr(estimator, "coef_"):
        return np.asarray(estimator.coef_, dtype=float), "Standardized feature coefficient"
    raise ValueError("当前模型没有可用的特征参数。")


def fitted_figure(analyzer, *, output=0, top=20):
    effects, title = native_effects(analyzer.model_.named_steps["model"])
    if output >= len(effects):
        raise ValueError("模型参数分量超出范围。")
    table = pd.DataFrame(effects.T, index=analyzer.feature_names)
    table.columns = [f"output_{i}" for i in range(len(effects))]
    shown = table.iloc[np.argsort(np.abs(effects[output]), kind="stable")[-top:]]
    return go.Figure(go.Bar(x=shown.iloc[:, output], y=shown.index, orientation="h")).update_layout(
        title=title,
        xaxis_title=title,
        yaxis_title="Feature ID",
        meta={"export_tables": {"model_effects": table.to_csv(index_label="feature_id")}},
    )


def pls_permutation(analyzer, *, repetitions, seed):
    if analyzer.model_name_ not in {"plsda", "pls-da"} or analyzer.train_groups_ is None:
        raise ValueError("置换图需要分组训练的 PLS-DA 模型。")
    x, labels = analyzer.X_train_, np.asarray(analyzer.y_train_)
    _, inverse = np.unique(analyzer.train_groups_, return_inverse=True)
    blocks = [np.flatnonzero(inverse == group) for group in range(inverse.max() + 1)]
    group_labels = np.array([labels[rows[0]] for rows in blocks])
    if np.any(labels != group_labels[inverse]):
        raise ValueError("同一独立来源含多个类别，当前检验要求整组标签可交换。")
    folds = analyzer.result_["training_parameters"]["cv_actual"]
    if x.size * folds * (repetitions + 1) > 30_000_000:
        raise ValueError("置换计算超过 3000 万训练矩阵值，请减少次数或输入特征。")
    classes = set(labels)
    group_ids = np.arange(len(blocks))
    pipeline = analyzer.model_

    def score(permuted_group_labels):
        y = permuted_group_labels[inverse]
        if pd.Series(permuted_group_labels).value_counts().min() < folds:
            return np.nan
        partition = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
        scores = []
        for train_groups, valid_groups in partition.split(group_ids, permuted_group_labels):
            train = np.concatenate([blocks[g] for g in train_groups])
            valid = np.concatenate([blocks[g] for g in valid_groups])
            if set(y[train]) != classes or set(y[valid]) != classes:
                return np.nan
            if analyzer.result_["smote"] and pd.Series(y[train]).value_counts().min() < 6:
                return np.nan
            estimator = clone(pipeline).fit(x[train], y[train])
            scores.append(balanced_accuracy_score(y[valid], estimator.predict(x[valid])))
        return float(np.mean(scores))

    observed = score(group_labels)
    if not np.isfinite(observed):
        raise ValueError("该种子无法获得完整类别的分组交叉验证，请选择其他种子。")
    rng = np.random.default_rng(seed)
    scores = np.asarray([score(rng.permutation(group_labels)) for _ in range(repetitions)])
    if not np.isfinite(scores).all():
        raise ValueError("部分置换无法形成完整分组折，当前设计不支持此置换检验。")
    p = float((1 + np.count_nonzero(scores >= observed - 1e-12)) / (repetitions + 1))
    figure = go.Figure(go.Histogram(x=scores, name="Permuted groups"))
    figure.add_vline(x=observed, line_dash="dash")
    return figure.update_layout(
        title="PLS-DA grouped permutation · Balanced accuracy",
        xaxis_title="Training CV balanced accuracy",
        yaxis_title="Permutation count",
        meta={
            "notes": [
                f"观测均衡准确率 {observed:.4f}，整组置换 p={p:.4g}。检验依赖各独立来源可交换。"
            ],
            "export_tables": {
                "null_scores": pd.DataFrame({"balanced_accuracy": scores}).to_csv(index=False),
                "test": pd.DataFrame(
                    [
                        dict(
                            observed=observed,
                            p_value=p,
                            repetitions=repetitions,
                            folds=folds,
                            seed=seed,
                        )
                    ]
                ).to_csv(index=False),
            },
        },
    )
