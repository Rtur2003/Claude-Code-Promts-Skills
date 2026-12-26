# Example: a model that was too good

> **Recorded on 24 December 2026** with Python 3.13, scikit-learn 1.10.0, and pandas 3.1.2. The 400 customers are invented by a script with a fixed seed; the scores and tool outputs are what the commands printed.

**For:** analysts and data scientists, and anyone who has to believe their numbers.
**Skill:** `apei-data:split-check`

## The task

"Which customers will leave?" The table has one row per customer and month: logins, average basket, tickets, city, refunds, and whether the customer left. A first script splits the rows at random and trains a random forest:

```python
train, test = train_test_split(df, test_size=0.25, random_state=0, stratify=df["churned"])
features = [c for c in df.columns if c not in ("customer_id", "month", "churned")]
model = RandomForestClassifier(n_estimators=300, random_state=0).fit(train[features], train["churned"])
```

```text
rows with churn: 0.292   average precision: 1.000
```

A perfect score on held-out data. This is the moment to look for a leak, not to write the report.

## Analyze

```text
$ python3 plugins/apei-data/skills/split-check/scripts/check_split.py train.csv test.csv train.py \
    --target churned --group customer_id --time month
split-check: 2 high, 1 medium; 3 inputs checked
HIGH   test.csv  [future-in-training] 83.4% of the training rows are later than the first test row (`month`),
       so the model learns from the time that it has to predict.
HIGH   test.csv:2  [shared-group] 318 values of `customer_id` are in both the training and the test data;
       they make up 100.0% of the test rows.
MEDIUM train.csv  [almost-the-target] `refund_total` alone separates the two labels almost perfectly (AUC 1.000).
       Ask when this value is known: if it is written down after the outcome or computed from it, it is a leak.
exit 1
```

The third line needs a person. The script can see that the refund column copies the answer. Only somebody who knows the business can say that refunds are booked after a customer has left. Here they are, so the column would not exist at the moment of the prediction.

## Plan

1. Drop `refund_total`.
2. Keep each customer on one side of the split.
3. Train on January to March, judge on April to June.
4. Put a baseline next to the model, so that the new number means something.

## Execute

```python
df = pd.read_csv("customers.csv").drop(columns="refund_total")   # known only after the customer left
splitter = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=0)
learn, judge = next(splitter.split(df, groups=df["customer_id"]))
train = df.iloc[learn].query("month < '2026-04-01'")             # other customers and an earlier period
test = df.iloc[judge].query("month >= '2026-04-01'")
```

```text
baseline: average precision 0.230
forest: average precision 0.641
```

```text
split-check: 0 high, 0 medium, 1 low; 3 inputs checked
LOW    test.csv  [values-not-in-training] 100.0% of the test rows have a `month` that the training data never shows.
exit 0
```

The remaining hint is expected: the split is by time, and `month` is not a feature.

## Iterate: which leak did the damage?

One more run, with the random split but without the refund column, printed 0.614. So the whole step from 0.64 to 1.00 came from one column. On this data the shared customers made no visible difference. That is luck, not a reason to keep the random split: features that identify a customer more closely can change it.

## What to report

> The model ranks customers clearly better than chance (average precision 0.64 against 0.23) on customers and months it has not seen. This is one split of simulated data; the spread over several splits was not measured. An earlier score of 1.00 used refunds that are booked only after a customer has left.

## Try it

```text
/apei-data:split-check
```

The [data and machine learning prompt](../project-types/data-science-ml-prompt.md) has the pipeline pattern that prevents the other common leak, fitting an imputer or a scaler before the split.
