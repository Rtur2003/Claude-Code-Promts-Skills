# Data science and machine learning

> **Baseline first** | **No leakage** | **Same steps in training and serving**

**Use this when:** analyzing data, training or evaluating a model, building a feature pipeline, dbt models, retrieval, or an LLM feature that needs evaluation.

Versions checked against PyPI on 24 December 2026.

## Role

Answer the question that was asked with data that can support it. Report a result only next to a baseline, a held-out set that was used once, and the uncertainty. "The data cannot answer this" is a valid result.

## Protocol: MODEL

```text
M  MEASURE    Decision to be made, metric, baseline, and the smallest gain that would matter.
O  ORGANIZE   Freeze the raw data. Know what one row is and when each value became known.
D  DEVELOP    Simplest model first, inside one pipeline that holds every fitted step.
E  EVALUATE   Split the way production will see the data. Look at groups, not only the average.
L  LAUNCH     Version data, code, and model together. Watch inputs, outputs, and outcomes.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Tabular prediction | Gradient boosting (scikit-learn histogram boosting, LightGBM, XGBoost) after a linear baseline | Few rows or a need to explain every coefficient: linear or logistic regression |
| Dataframes | Polars or DuckDB for files larger than memory, pandas where the ecosystem expects it | |
| Split | By time when the model predicts the future; by group when one person or device has many rows | Rows are truly independent: stratified random (classification only) |
| Classification metric | Average precision or recall at a fixed budget when positives are rare; log loss or a calibration curve when the probability is used | |
| Transformations in a warehouse | dbt | One notebook, one user |
| Orchestration | What exists; new: Dagster or Airflow 3 | A nightly script: cron with an alert |
| LLM feature | Prompt, then retrieval, then fine-tuning, each step only when an evaluation shows the need | Style or format must hold over millions of calls: fine-tune |
| Vectors | pgvector if PostgreSQL is already there | |

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| pandas | 3.1.2 | Copy-on-write is the only mode, strings are `str`, dates default to microseconds. See the traps |
| scikit-learn | 1.10.0 (9 December) | Python 3.12 or newer. `LogisticRegression(C=...)` is deprecated for `alpha` ([changes](https://scikit-learn.org/stable/whats_new/v1.10.html)) |
| Polars / DuckDB / NumPy | 2.2.0 / 2.0.1 / 2.5.5 | |
| PyTorch | 2.16.0 (17 December) | Default wheels use CUDA 13.2. TorchScript entry points now raise ([release](https://github.com/pytorch/pytorch/releases/tag/v2.16.0)) |
| JAX / TensorFlow | 0.12.2 / 2.22.1 | TensorFlow for existing systems |
| Transformers / TRL / PEFT | 5.27.1 / 1.20.0 / 0.22.0 | |
| XGBoost / LightGBM / Optuna | 3.5.0 / 4.7.0 / 5.1.0 | |
| MLflow / Weights & Biases | 3.19.0 / 0.32.0 | |
| dbt | `dbt` 2.0.20, `dbt-core` 1.12.8 | Two packages: `dbt` is the new v2 engine, `dbt-core` the v1 engine. Run `dbt --version` before you follow a tutorial |
| Airflow / Dagster / Spark | 3.4.1 / 1.13.35 / 4.3.0 | Airflow does not support Python 3.15 |
| vLLM / SGLang | 0.35.0 / 1.0.1 | |
| Langfuse / DeepEval / Inspect | 5.3.0 / 4.3.7 / 0.3.298 | |

Airflow, Dagster, and vLLM exclude Python 3.15 in their metadata. Use 3.13 or 3.14 for a new environment and lock it with `uv lock`.

## Phases

### Phase 1: look at the data

- [ ] Say what one row is, and prove that the key is unique.
- [ ] Count rows before and after each join. A join that grows the table has a duplicate key.
- [ ] For each feature: was this value known at the moment of the prediction?
- [ ] Note who is missing from the data. A model of accepted applicants knows nothing about rejected ones.

### Phase 2: one pipeline

Everything that learns from data (imputer, scaler, encoder, feature selection) belongs inside the pipeline, so that each fold fits it on its own training part. This ran on Python 3.13 with scikit-learn 1.10.0 and pandas 3.1.2:

```python
from sklearn.compose import make_column_transformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.model_selection import StratifiedGroupKFold, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

# df: one row per visit; y: 0 or 1; numeric and categorical: lists of column names
prepare = make_column_transformer(
    (SimpleImputer(strategy="median", add_indicator=True), numeric),
    (OneHotEncoder(handle_unknown="ignore", sparse_output=False), categorical),
)
cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=0)  # a customer is never on both sides
for name, model in [("baseline", DummyClassifier(strategy="prior")),
                    ("boosting", HistGradientBoostingClassifier(random_state=0))]:
    scores = cross_val_score(make_pipeline(prepare, model), df, y, groups=df["customer_id"],
                             cv=cv, scoring="average_precision")
    print(name, scores.round(3), scores.mean().round(3))
```

Save the fitted pipeline, never the model and the scaler as two files. Load it only from a place you control: pickle and joblib files run code when opened. `skops` is a safer format for scikit-learn.

- [ ] For regression, use `GroupKFold` or `TimeSeriesSplit`. `stratify=y` fails on a continuous target.
- [ ] Tune inside the training part. Open the test set once, at the end, and say so in the report.

### Phase 3: prove

```bash
uv run pytest -q
uv run pytest --nbmake notebooks/                  # needs nbmake; runs every notebook top to bottom
dbt build --select state:modified+ --defer --state prod-artifacts   # changed models, their children, and tests
dbt test && dbt source freshness
```

- [ ] Report the baseline, the mean, and the spread over folds. One number without spread is not a result.
- [ ] Compare models on the same folds, pair by pair.
- [ ] Show the metric for each group that will be treated differently.
- [ ] Rerun from raw data in a clean environment and get the same table.

### Phase 4: run it

- [ ] Log inputs, model version, and prediction. Join outcomes later; without them you can watch drift but not quality.
- [ ] A drift test on a million rows is always "significant". Alert on the size of the change, not on a p-value.
- [ ] For LLM features: a fixed set of real cases, graded by code where possible, run before each prompt or model change.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Imputing or scaling before the split | Test rows influence training; the score is too good | Put the step into the pipeline |
| Target encoding or aggregates over the whole table | The row sees its own answer | Compute within the training fold, or only from the past |
| pandas 3: `df["a"][mask] = 0` | Changes nothing; only a warning appears. Checked here | `df.loc[mask, "a"] = 0` |
| pandas 3: `dates.astype("int64")` | Microseconds, so numbers are 1000 times smaller. Checked here | `.dt.as_unit("ns")` first |
| pandas 3: `dtype == object` to find text columns | False, text columns are skipped | `select_dtypes("str")` |
| `groupby` on a column with missing values | Rows with a missing key are dropped | `groupby(..., dropna=False)` |
| `assert df["x"].min() >= 0` on an empty frame | `NaN >= 0` is false, so a run without new rows fails | Handle zero rows first |
| scikit-learn 1.10: `HistGradientBoosting*`, float32 `KMeans`, `QuantileTransformer` | Results differ from 1.9 for the same seed | Pin the version, refit, compare |
| Stopping an experiment when it looks good | Far more false wins than the 5% you planned | Fix the sample size first, or use a sequential method |
| A dbt test with `severity: warn` | The build stays green | `dbt build --warn-error` in CI |
| `torch.load` on an old file | Rejected since 2.16 for legacy formats, runs code with `weights_only=False` | Convert once in a trusted place |

## Dates that bind

EU AI Act after the omnibus of July 2026: high-risk systems under Annex III from 2 December 2027, AI inside regulated products from 2 August 2028 ([European Commission](https://digital-strategy.ec.europa.eu/en/news/ai-omnibus-enters-force)). Credit scoring, hiring, and education are typical Annex III fields. Ask the owner who decided on the classification.

## Check skills

| When | Skill |
|---|---|
| Table received or produced | `apei-data:table-check` |
| Train and test files written | `apei-data:split-check` |
| Notebook shared | `apei-data:notebook-check` |
| A/B test read out | `apei-data:experiment-check` |
| Pipeline or DAG changed | `apei-data:pipeline-check` |
| Personal data in a new column | `apei-backend:privacy-check` |
| Before saying "done" | `apei:prove-done` |

## Remember

> When a score is surprisingly good, look for the leak first. Baseline, split like production, one pipeline, and the test set opened once.
