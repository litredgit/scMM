"""Batch adjustment methods adapted from SCMM-GUI 0.4.0."""
# ruff: noqa: RUF001

import numpy as np
import pandas as pd

from scMM.util.observations import missing_labels

from .exploration import matrix


def correct(data, *, layer=None, batch_key, method, covariates=(), reference=None, scale=False):
    required = [batch_key, *covariates]
    if len(set(required)) != len(required) or any(key not in data.obs for key in required):
        raise ValueError("请选择不同且有效的批次列与协变量。")
    if data.n_obs * data.n_vars > 10_000_000:
        raise ValueError("校正输入超过 1000 万个值，请先缩小矩阵。")
    if any(missing_labels(data.obs[column]).any() for column in required):
        raise ValueError("批次及协变量必须完整。")
    batch = data.obs[batch_key].astype(str)
    labels = pd.unique(batch)
    if len(labels) < 2 or (batch.str.strip() == "").any():
        raise ValueError("请选择至少两个非空批次。")
    values = np.asarray(matrix(data, layer), dtype=np.float64)
    if not values.size or not np.isfinite(values).all():
        raise ValueError("批次校正要求有限强度。")
    if method == "location_scale":
        if covariates:
            raise ValueError("位置/尺度校正不支持协变量，请选线性校正或 ComBat。")
        if reference is not None and reference not in labels:
            raise ValueError("参考批次不在当前数据内。")
        target = values if reference is None else values[batch.eq(reference).to_numpy()]
        center = np.median(target, axis=0)
        spread = np.std(target, axis=0)
        result = np.empty_like(values)
        for label in labels:
            mask = batch.eq(label).to_numpy()
            group = values[mask]
            residual = group - np.median(group, axis=0)
            if scale:
                deviations = np.std(group, axis=0)
                residual *= np.divide(
                    spread,
                    deviations,
                    out=np.ones_like(spread),
                    where=(deviations > 0) & (spread > 0),
                )
            result[mask] = residual + center
    else:
        if method not in {"linear", "combat"}:
            raise ValueError("未知的批次校正方法。")
        cov_frame = data.obs[list(covariates)].copy()
        categorical = cov_frame.select_dtypes(include=["object", "string", "category"]).columns
        for col in categorical:
            if isinstance(cov_frame[col].dtype, pd.CategoricalDtype):
                cov_frame[col] = cov_frame[col].cat.remove_unused_categories()
        columns = (
            len(labels)
            + len(covariates)
            - len(categorical)
            + sum(cov_frame[col].nunique() - 1 for col in categorical)
        )
        if len(values) <= columns:
            raise ValueError("批次与协变量设计须保留正的残差自由度。")
        if len(values) * columns > 10_000_000:
            raise ValueError("批次校正设计矩阵超过 1000 万个值，请检查分类列或缩小矩阵。")
        if method == "combat" and batch.value_counts().min() < 2:
            raise ValueError("ComBat 需要每批至少两个观测。")
        protected = (
            pd.get_dummies(cov_frame, columns=categorical, drop_first=True, dtype=float)
            if len(categorical)
            else cov_frame
        )
        indicators = pd.get_dummies(batch, drop_first=True, dtype=float)
        parts = [np.ones((len(values), 1)), indicators.to_numpy()]
        if not protected.empty:
            parts.insert(1, protected.to_numpy(dtype=float))
        design = np.column_stack(parts)
        if not np.isfinite(design).all() or np.linalg.matrix_rank(design) < design.shape[1]:
            raise ValueError("批次和协变量存在完全混杂、常量列或无效值，无法独立估计。")
        if method == "linear":
            columns = indicators.shape[1]
            coefficients = np.linalg.lstsq(design, values, rcond=None)[0][-columns:]
            effects = indicators.to_numpy() @ coefficients
            result = values - effects + effects.mean(axis=0)
        else:
            from anndata import AnnData

            try:
                from scanpy.pp import combat
            except ImportError as exc:
                raise ValueError("服务器未安装 Scanpy，无法运行 ComBat。") from exc
            varying = np.ptp(values, axis=0) > 0
            result = values.copy()
            if varying.any():
                covariate_names = [f"covariate_{index}" for index in range(protected.shape[1])]
                frame = pd.DataFrame(
                    protected.to_numpy(dtype=float), columns=covariate_names, index=data.obs_names
                )
                frame["batch"] = pd.Categorical(batch)
                try:
                    with np.errstate(divide="ignore", invalid="ignore", over="raise"):
                        result[:, varying] = combat(
                            AnnData(values[:, varying], obs=frame),
                            "batch",
                            covariates=covariate_names or None,
                            inplace=False,
                        )
                except (FloatingPointError, np.linalg.LinAlgError) as exc:
                    raise ValueError("ComBat 无法估计当前批次的方差。") from exc
    if not np.isfinite(result).all():
        raise ValueError("批次校正产生非有限值。")
    return result
