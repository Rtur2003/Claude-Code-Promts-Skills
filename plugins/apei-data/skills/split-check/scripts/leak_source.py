"""Finds leakage between training and test data in Python code: what is fitted before the split, or on the test set.

It follows variables through one module, notebook, or function in the order of the statements. It never runs
the code. Standard library only, Python 3.10 or newer.
"""

import ast
import copy
import re

SUPERVISED = {"SelectKBest", "SelectPercentile", "SelectFromModel", "SelectFpr", "SelectFdr", "SelectFwe", "GenericUnivariateSelect", "RFE", "RFECV", "SequentialFeatureSelector", "TargetEncoder", "LeaveOneOutEncoder",
              "CatBoostEncoder", "JamesSteinEncoder", "MEstimateEncoder", "WOEEncoder", "BorutaPy", "LinearDiscriminantAnalysis", "PLSRegression"}
RESAMPLERS = {"SMOTE", "SMOTENC", "SMOTEN", "SMOTETomek", "SMOTEENN", "ADASYN", "BorderlineSMOTE", "SVMSMOTE", "KMeansSMOTE", "RandomOverSampler"}
PLAIN = {"StandardScaler", "MinMaxScaler", "MaxAbsScaler", "RobustScaler", "QuantileTransformer", "PowerTransformer", "SimpleImputer", "KNNImputer", "IterativeImputer", "Imputer", "PCA", "IncrementalPCA", "KernelPCA",
         "TruncatedSVD", "FastICA", "NMF", "TfidfVectorizer", "TfidfTransformer", "CountVectorizer", "KBinsDiscretizer", "VarianceThreshold", "FactorAnalysis"}
ENCODERS = {"LabelEncoder", "OrdinalEncoder", "OneHotEncoder", "LabelBinarizer", "MultiLabelBinarizer", "BinaryEncoder", "CountEncoder"}
CONTAINERS = {"Pipeline", "make_pipeline", "ColumnTransformer", "make_column_transformer", "FeatureUnion", "make_union"}
SEARCH = {"GridSearchCV", "RandomizedSearchCV", "HalvingGridSearchCV", "HalvingRandomSearchCV", "BayesSearchCV", "OptunaSearchCV"}
CROSS = {"cross_val_score", "cross_validate", "cross_val_predict", "learning_curve", "validation_curve", "permutation_test_score"}
LOOSE = {"KMeans", "MiniBatchKMeans", "DBSCAN", "HDBSCAN", "TSNE", "UMAP", "AgglomerativeClustering", "MDS", "Isomap", "GaussianMixture", "TemperatureScaling", "IsotonicRegression", "CalibratedClassifierCV", "SpectralClustering"}
KNOWN = SUPERVISED | RESAMPLERS | PLAIN | ENCODERS | CONTAINERS | SEARCH
MODEL = re.compile(r"(?:Classifier|Regressor|Regression|SVC|SVR|NB|Ridge|Lasso|ElasticNet|Perceptron|CV|Sequential|Ranker)$")
TEST_NAME = re.compile(r"(?:^|_)(?:x|y|d|df|lgb|xgb|data|features?|labels?|images?|texts?|target)?_?(?:test|te|tst|holdout|hold_out)_?(?:(?:x|y|df|ds|dl|data|dataset|loader|dataloader|set|features?|labels?|scaled|images?|texts?|target|imp|enc|std|norm))?$", re.I)
STATISTIC = {"mean", "median", "mode", "std", "min", "max", "quantile", "var"}
SPARK_AGGREGATES = {"mean", "avg", "sum", "median", "stddev", "max", "min", "first", "last"}
WINDOWS = re.compile(r"^(?:(?:create|make|build|get|generate|to|split)_(?:sequences?|(?:sliding_|time_)?windows?|lagged\w*)|sliding_?windows?(?:_view)?|series_to_supervised)$", re.I)
AUGMENT = re.compile(r"^(?:data_?)?augment(?:_?(?:data|dataset|images?|texts?|samples?|batch|x|xy))?$|^(?:generate|create|make|get)_augment\w*$", re.I)
PIPED = {"batch", "map", "prefetch", "filter", "repeat", "unbatch", "padded_batch", "enumerate", "with_options", "apply", "take", "skip"}
SCORE = re.compile(r"(?:^|_)(?:test|te)_?(?:avg_|mean_|epoch_)?(?:loss|acc|accuracy|auc|f1|score|error|err|bleu|map|miou|iou|rmse|mae|mse|top1|acc1|perplexity|ppl)$", re.I)
VALIDATION = re.compile(r"(?:^|_)(?:val|valid|validation|dev)(?:$|_|\d|set|data)|^(?:x|y)val", re.I)
ACTION = re.compile(r"^(?:pre_?process|transforms?|augment|load|get|make|process|prepare|run|do|is|on|build|create|parse|read|tokenize|scale|resize|encode|normali[sz]e|run|n|num|len|size)_", re.I)  # `preprocess_test` is a function
TRAIN_NAME = re.compile(r"(?:^|_)train(?:$|_|set|data|loader|x|y)", re.I)


class Value:
    """What is known about a variable."""

    def __init__(self, taints=(), test=False, train=False, cls="", inner=(), frame=None, dropped=(), column=None, columns=None, lagged=0, fitted=(), source=""):
        self.taints, self.test, self.train = tuple(taints), test, train
        self.cls, self.inner, self.fitted = cls, tuple(inner), tuple(fitted)  # an estimator, what is inside a pipeline, and what it saw
        self.frame, self.dropped, self.column, self.columns, self.lagged = frame, frozenset(dropped), column, columns, lagged
        self.source = source  # the variable that a column was taken from
        self.stops = False  # an estimator that stops early or keeps the best round
        self.numbers_only = False  # select_dtypes: a target that is text is gone
        self.statistic = self.centered = False  # an average or spread of all rows, and data that had one subtracted
        self.reshuffles = 0  # line of a tf.data shuffle that gives another order in each epoch
        self.aggregate = None  # (columns, line) of a Spark groupBy, before it is joined back


def last(node):
    """The last name of a dotted path: `sklearn.preprocessing.StandardScaler` -> StandardScaler."""
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def keyword(call, *names):
    return next((k.value for k in call.keywords if k.arg in names), None)


def literal_strings(node):
    """A string or a list of strings as a set, or None when it is not written out."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        parts = [literal_strings(e) for e in node.elts]
        return set().union(*parts) if all(p is not None for p in parts) else None
    return None


def is_true(node):
    return isinstance(node, ast.Constant) and node.value is True


def of_all_rows(call):
    """`x.mean()`, `x.mean(0)`, `np.std(x, axis=0)`; an average along each row is no leak."""
    along = keyword(call, "axis", "dim")
    if along is None:
        rest = call.args[1:] if isinstance(call.func, ast.Attribute) and last(call.func.value) in ("np", "numpy", "torch", "tf") else call.args
        along = rest[0] if rest else None
    if isinstance(along, (ast.Tuple, ast.List)):
        along = along.elts[0] if along.elts else None
    return along is None or isinstance(along, ast.Constant) and along.value in (0, "index", None)


def is_split(node):
    """`train_test_split(...)`, `data.train_test_split(...)`, `df.randomSplit(...)`, `random_split(...)`"""
    return isinstance(node, ast.Call) and last(node.func) in ("train_test_split", "randomSplit", "random_split", "iterative_train_test_split")


class Flow:
    """One scope. `add(severity, rule, line, message)` receives the findings."""

    def __init__(self, add, seeded, imports, labels=(), modules=()):
        self.add, self.seeded, self.imports, self.labels, self.modules = add, seeded, imports, set(labels), set(modules)
        self.values, self.frames, self.said = {}, 0, set()
        self.lists, self.options = {}, {}  # lists and dictionaries that are written out: name -> node, name -> keys
        self.cuts, self.loaded, self.stoppers = {}, {}, set()

    def say(self, severity, rule, line, message):
        if (rule, line) not in self.said:
            self.said.add((rule, line))
            self.add(severity, rule, line, message)

    # ---- statements

    def run(self, body):
        for node in body:
            self.statement(node)

    def statement(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return  # own scope
        if isinstance(node, ast.Assign):
            value = self.expression(node.value)
            self.remember(node)
            for target in node.targets:
                self.assign(target, value, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            self.assign(node.target, self.expression(node.value), node.value)
        elif isinstance(node, ast.AugAssign):
            by, old = self.expression(node.value), self.expression(node.target)
            value = self.merge([by, old])
            self.scaled(node.op, old, by, value, node.lineno)
            self.assign(node.target, value, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            self.expression(node.iter)
            if isinstance(node.iter, ast.Call) and last(node.iter.func) == "split" and isinstance(node.target, ast.Tuple):
                self.check_folds(node)
            self.run(node.body)
            self.run(node.orelse)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and last(node.value.func) in ("append", "extend") and isinstance(node.value.func, ast.Attribute) and isinstance(node.value.func.value, ast.Name):
            value, name = self.expression(node.value), node.value.func.value.id
            taints = tuple(t for t in value.taints if t[0] == "augmentation")
            if taints:  # images.append(augment(image))
                self.values[name] = self.merge([self.values.get(name, Value()), Value(taints)])
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                    self.drop(target.value.id, literal_strings(target.slice))
        elif isinstance(node, (ast.If, ast.While, ast.With, ast.AsyncWith, ast.Try)):
            for part in ast.iter_child_nodes(node):
                if isinstance(part, ast.expr):
                    self.expression(part)
                elif isinstance(part, ast.withitem):
                    self.expression(part.context_expr)
            if isinstance(node, ast.If):
                self.check_best(node)
            for name in ("body", "orelse", "finalbody"):
                self.run(getattr(node, name, []))
            for handler in getattr(node, "handlers", []):
                self.run(handler.body)
        else:
            for part in ast.iter_child_nodes(node):
                if isinstance(part, ast.expr):
                    self.expression(part)

    def remember(self, node):
        """Lists and dictionaries that a later call receives by name, and data sets loaded twice."""
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            self.lists[target.id] = node.value
            source = node.value
            if isinstance(source, ast.Dict):
                self.options[target.id] = {k.value: v for k, v in zip(source.keys, source.values) if isinstance(k, ast.Constant)}
            elif isinstance(source, ast.Call) and last(source.func) == "dict":
                self.options[target.id] = {k.arg: k.value for k in source.keywords}
            if isinstance(source, ast.Call) and (is_true(keyword(source, "train")) or isinstance(keyword(source, "split"), ast.Constant) and keyword(source, "split").value == "train"):
                what = (last(source.func), *(ast.unparse(a) for a in source.args), *sorted(ast.unparse(k) for k in source.keywords if k.arg not in ("train", "split", "transform", "target_transform", "download", "streaming")))
                if TEST_NAME.search(target.id) and not TRAIN_NAME.search(target.id):
                    if what in self.loaded and "own_split" not in self.values:
                        how = "train=True" if is_true(keyword(source, "train")) else 'split="train"'
                        self.say("HIGH", "test-is-training-data", source.lineno, f"`{target.id}` is loaded with `{how}`, the same rows as `{self.loaded[what]}`. The test score is a score on the training rows. Load the test part.")
                else:
                    self.loaded.setdefault(what, target.id)

    @staticmethod
    def scaled(op, left, right, result, line):
        """(x - mean) / std, in one line or in several."""
        if isinstance(op, ast.Sub) and right.statistic and not left.statistic:
            result.centered = True
        elif isinstance(op, ast.Div) and left.centered and right.statistic:
            result.taints += (("scaling by hand", line, "MEDIUM"),)

    def check_best(self, node):
        """`if test_loss < best_loss: torch.save(...)`"""
        names = [last(n) for n in ast.walk(node.test) if isinstance(n, (ast.Name, ast.Attribute))]
        score = next((n for n in names if SCORE.search(n) and "best" not in n.lower()), None)
        if not score or not any("best" in n.lower() for n in names):
            return
        for call in (c for part in node.body for c in ast.walk(part) if isinstance(c, ast.Call)):
            name = last(call.func)
            if name in ("save", "save_checkpoint", "save_model", "save_weights", "save_pretrained", "state_dict") and "optim" not in ast.unparse(call.func):
                self.say("MEDIUM", "tuned-on-test", node.lineno, f"The model is kept when `{score}` is better than before, so the test set chooses the epoch, and the reported score is the best of all epochs. Choose with a validation set, and use the test set once at the end.")
                return

    def drop(self, name, columns):
        value = self.values.get(name)
        if value and columns is not None:
            value.dropped |= columns
        elif value:
            value.frame = None  # nobody can say which columns are left

    def assign(self, target, value, source):
        if isinstance(target, (ast.Tuple, ast.List)):
            if is_split(source):
                self.split_targets(target, source)
            elif isinstance(source, ast.Tuple) and len(source.elts) == len(target.elts):
                for part, item in zip(target.elts, source.elts):
                    self.assign(part, self.expression(item, again=True), item)
            else:
                for part in target.elts:
                    self.assign(part, self.named(part, value), None)
        elif isinstance(target, ast.Name):
            self.check_cut(target, source)
            result = self.values[target.id] = self.named(target, value)
            if VALIDATION.search(target.id) and not isinstance(source, ast.Name):  # val = test.take(100): cut off for this purpose
                result.test = False
        elif isinstance(target, ast.Subscript):  # df["x"] = scaler.fit_transform(df[["x"]])
            base = target.value.value if isinstance(target.value, ast.Attribute) else target.value
            if isinstance(base, ast.Name):
                old = self.values.setdefault(base.id, self.named(base, Value()))
                old.taints += tuple(t for t in value.taints if t not in old.taints)
                old.lagged = old.lagged or value.lagged
                added = literal_strings(target.slice)
                if added:
                    old.dropped -= added
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
            self.values["self." + target.attr] = value

    def named(self, target, value):
        """A copy, so that later changes to one variable do not touch the other. The name says test or train when the value does not."""
        result = copy.copy(value)
        if isinstance(target, ast.Name) and not value.cls:
            if TEST_NAME.search(target.id) and not re.search(r"train", target.id, re.I) and not ACTION.search(target.id):
                result.test = True
            if re.search(r"(?:^|_)train(?:$|_)", target.id, re.I):
                result.train, result.test = True, value.test and value.train
        return result

    def check_cut(self, target, source):
        """`test = data[n:]`, or `X_test = X[test_index]`: a split without a function."""
        if not isinstance(source, ast.Subscript) or not TEST_NAME.search(target.id) or TRAIN_NAME.search(target.id):
            return
        base = source.value.value if isinstance(source.value, ast.Attribute) and source.value.attr in ("iloc", "loc", "values") else source.value
        where = source.slice.elts[0] if isinstance(source.slice, ast.Tuple) and source.slice.elts else source.slice
        value = self.values.get(base.id) if isinstance(base, ast.Name) else None
        late = isinstance(where, ast.Slice) and where.lower is not None and not (isinstance(where.lower, ast.Constant) and not where.lower.value)
        if value and not value.test and not value.train and (late or isinstance(where, ast.Name) and re.search(r"test", where.id, re.I)):
            self.judge_taints([value], source.lineno)

    def split_targets(self, target, call):
        inputs = [a for a in call.args if not isinstance(a, ast.Starred)]
        for index, part in enumerate(target.elts):
            source = self.expression(inputs[index // 2], again=True) if index // 2 < len(inputs) and last(call.func) == "train_test_split" and isinstance(call.func, ast.Name) else Value()
            value = Value((), False, False, "", (), source.frame, source.dropped, source.column, source.columns, source.lagged)
            value.numbers_only = source.numbers_only
            if isinstance(part, ast.Name):
                second = index % 2 == 1
                is_validation = re.search(r"val|dev|eval|cal", part.id, re.I)
                value.test, value.train = second and not is_validation and not re.search(r"train", part.id, re.I), not second
                self.values[part.id] = value

    # ---- expressions

    def merge(self, values):
        taints = tuple(dict.fromkeys(t for v in values for t in v.taints))
        framed = [v for v in values if v.frame is not None]
        only = framed[0] if len(framed) == 1 else None
        return Value(taints, any(v.test for v in values), any(v.train for v in values), frame=only.frame if only else None, dropped=only.dropped if only else (), columns=only.columns if only else None,
                     lagged=next((v.lagged for v in values if v.lagged), 0))

    def expression(self, node, again=False):
        """The value of an expression. Findings are reported on the way, unless it is read `again`."""
        if node is None or isinstance(node, (ast.Constant, ast.Lambda)):
            return Value()
        if isinstance(node, ast.Name):
            return self.values.get(node.id) or self.named(node, Value())
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "self":
                return self.values.get("self." + node.attr, Value())
            return self.expression(node.value, again)
        if isinstance(node, ast.Subscript):
            base = self.expression(node.value, again)
            wanted = literal_strings(node.slice)
            result = self.named(ast.Constant(0), base)
            if wanted is not None and isinstance(node.slice, ast.Constant):
                result.column, result.columns, result.source = node.slice.value, wanted, getattr(node.value, "id", "")
            elif wanted is not None:
                result.columns = wanted
            elif not isinstance(node.slice, ast.Slice):
                result.frame = None
            return result
        if isinstance(node, ast.Call):
            return self.call(node, again)
        if isinstance(node, ast.BinOp):
            left, right = self.expression(node.left, again), self.expression(node.right, again)
            result = self.merge([left, right])
            result.frame = None
            result.statistic = (left.statistic or isinstance(node.left, ast.Constant)) and (right.statistic or isinstance(node.right, ast.Constant)) and (left.statistic or right.statistic)
            result.centered = left.centered and isinstance(node.right, ast.Constant)
            self.scaled(node.op, left, right, result, node.lineno)
            return result
        return self.merge([self.expression(part, again) for part in ast.iter_child_nodes(node) if isinstance(part, ast.expr)] or [Value()])

    def call(self, node, again):
        name = last(node.func)
        arguments = [self.expression(a.value if isinstance(a, ast.Starred) else a, again) for a in node.args] + [self.expression(k.value, again) for k in node.keywords]
        receiver = self.expression(node.func.value, again) if isinstance(node.func, ast.Attribute) else Value()
        if name in KNOWN | LOOSE or MODEL.search(name) and name[:1].isupper():
            inner = [n for part in [*node.args, *(k.value for k in node.keywords)] for sub in ast.walk(part) if isinstance(sub, ast.Call) for n in [last(sub.func)] if n in KNOWN]
            inner += [c for part in [*node.args, *(k.value for k in node.keywords)] for sub in ast.walk(part) if isinstance(sub, ast.Name) and sub.id in self.values for c in (self.values[sub.id].cls, *self.values[sub.id].inner) if c]
            result = Value(cls=name, inner=inner)
            result.stops = self.stops_early(node)
            return result
        if name == "set_params" and receiver.cls and isinstance(node.func.value, ast.Name) and node.func.value.id in self.values:
            self.values[node.func.value.id].stops = receiver.stops or self.stops_early(node)
            return receiver
        if name == "TrainingArguments" or name == "Seq2SeqTrainingArguments":
            result = Value()
            result.stops = is_true(keyword(node, "load_best_model_at_end"))
            return result
        if name in ("Trainer", "Seq2SeqTrainer", "SFTTrainer") and not again:
            self.check_trainer(node)
        if name == "train" and not again and (keyword(node, "evals", "valid_sets") is not None or len(node.args) > 3):
            self.check_watched(node, keyword(node, "evals", "valid_sets") or node.args[3], "valid_sets" if keyword(node, "valid_sets") is not None else "evals", "", self.stops_early(node))
        if is_split(node) and not again:
            self.check_split(node, [receiver, *arguments] if last(node.func) == "randomSplit" else arguments or [receiver])
            return self.merge([receiver, *arguments])
        if name in CROSS and not again:
            self.check_cross(node, arguments[1:] or arguments, name)
            return Value()
        if name in ("fit", "fit_transform", "fit_resample", "fit_sample", "partial_fit", "fit_predict") and isinstance(node.func, ast.Attribute):
            return self.fit(node, name, receiver, arguments, again)
        if name == "transform" and receiver.cls:
            data = arguments[0] if arguments else Value()
            result = self.merge([data])
            result.taints += tuple(t for t in receiver.fitted if t not in result.taints)
            if receiver.cls in CONTAINERS:
                result.frame = None  # it may have chosen columns
            return result
        if name in ("score", "predict", "predict_proba") and receiver.cls:
            return Value(test=any(a.test for a in arguments))
        if name == "resample" and self.imports.get("resample", "").startswith("sklearn") or name == "sample" and isinstance(node.func, ast.Attribute):
            replace = keyword(node, "replace")
            default = name == "resample" and replace is None
            if default and keyword(node, "n_samples") is not None or isinstance(replace, ast.Constant) and replace.value is True:
                result = self.merge([receiver, *arguments])
                result.taints += (("copying rows (oversampling)", node.lineno, "HIGH"),)
                return result
        if AUGMENT.search(name) and arguments and not any(a.train or a.test for a in arguments):
            result = self.merge(arguments)
            result.taints += (("augmentation", node.lineno, "MEDIUM"),)
            return result
        if name in STATISTIC and isinstance(node.func, ast.Attribute):
            result = self.merge([receiver, *arguments])
            result.frame, result.statistic = None, not result.train and of_all_rows(node)
            return result
        if WINDOWS.search(name) and arguments and not any(a.train or a.test for a in arguments):
            result = self.merge(arguments)
            result.frame, result.lagged = None, result.lagged or node.lineno
            return result
        if self.modules & {"pyspark"} and name in ("withColumn", "agg", "join"):
            return self.spark(node, name, receiver, arguments)
        if name in PIPED | {"shuffle", "cache"} and isinstance(node.func, ast.Attribute) and "tensorflow" in self.modules and "datasets" not in self.modules:
            return self.tf_data(node, name, receiver, arguments, again)
        if name in ("concat", "concatenate", "vstack", "hstack", "append", "merge", "join"):
            result = self.merge([receiver, *arguments])
            result.frame = None
            return result
        if name in ("copy", "reset_index", "dropna", "fillna", "sort_values", "astype", "sample", "head", "drop_duplicates", "replace", "to_frame", "values", "to_numpy", "drop", "rename", "query", "shift", "rolling", "pop", "transform", "get_dummies", "map", "select_dtypes"):
            return self.pandas(node, name, receiver, arguments)
        if name in ("read_csv", "read_parquet", "read_excel", "read_json", "read_feather", "read_sql", "read_table", "DataFrame"):
            self.frames += 1
            return Value(frame=self.frames)
        result = self.merge([receiver, *arguments])
        result.frame = None
        return result

    def pandas(self, node, name, receiver, arguments):
        result = self.named(ast.Constant(0), receiver)
        if name == "drop":
            columns = keyword(node, "columns", "labels") or (node.args[0] if node.args else None)
            dropped = literal_strings(columns)
            axis = keyword(node, "axis") or (node.args[1] if len(node.args) > 1 else None)
            if dropped is None and not (axis is None and keyword(node, "columns") is None and columns is not None and not isinstance(columns, ast.Name)):
                result.frame = None
            result.dropped |= dropped or set()
            inplace = keyword(node, "inplace")
            if isinstance(inplace, ast.Constant) and inplace.value and isinstance(node.func.value, ast.Name):
                self.drop(node.func.value.id, dropped)
        elif name == "pop" and node.args and isinstance(node.func.value, ast.Name):
            self.drop(node.func.value.id, literal_strings(node.args[0]))
            result.column = node.args[0].value if isinstance(node.args[0], ast.Constant) else None
        elif name == "select_dtypes":
            result.numbers_only = True
        elif name in ("rename", "replace", "map"):
            result.frame = None if name == "rename" else result.frame
            result.taints += tuple(t for a in arguments for t in a.taints)
        elif name == "get_dummies":
            result = self.merge(arguments)
            result.numbers_only = any(a.numbers_only for a in arguments)
        elif name in ("shift", "rolling"):
            result.lagged = result.lagged or node.lineno
        elif name == "fillna":
            source = node.args[0] if node.args else keyword(node, "value")
            if source is not None and any(isinstance(n, ast.Call) and last(n.func) in STATISTIC and self.expression(n.func, again=True).train is False for n in ast.walk(source)):
                result.taints += (("filling gaps with an average", node.lineno, "MEDIUM"),)
        elif name == "transform":
            grouped = next((n for n in ast.walk(node.func) if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Call) and last(n.value.func) == "groupby"), None)
            how = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else ""
            column = literal_strings(grouped.slice) if grouped is not None else None
            if how in ("mean", "sum", "median", "std") and column:
                result.taints += (("group statistic of " + "/".join(sorted(column)), node.lineno, frozenset(column)),)
        return result

    def spark(self, node, name, receiver, arguments):
        """A group average as a feature: `withColumn("x", avg("y").over(...))`, or groupBy and join."""
        result = self.merge([receiver, *arguments])
        result.frame = None
        columns = set()
        for call in (c for part in node.args for c in ast.walk(part) if isinstance(c, ast.Call)):
            if last(call.func) in SPARK_AGGREGATES and call.args and isinstance(call.args[0], (ast.Constant, ast.Call, ast.Attribute, ast.Subscript)):
                columns |= {n.value for n in ast.walk(call.args[0]) if isinstance(n, ast.Constant) and isinstance(n.value, str)} | {n.attr for n in ast.walk(call.args[0]) if isinstance(n, ast.Attribute)}
        if name == "withColumn" and columns and any(isinstance(c, ast.Call) and last(c.func) == "over" for c in ast.walk(node)):
            result.taints += (("group statistic of " + "/".join(sorted(columns)), node.lineno, frozenset(columns)),)
        elif name == "agg":
            result.aggregate = (frozenset(columns), node.lineno) if columns else None
        elif name == "join":
            for columns, line in filter(None, (v.aggregate for v in (receiver, *arguments))):
                result.taints += (("group statistic of " + "/".join(sorted(columns)), line, columns),)
        return result

    def tf_data(self, node, name, receiver, arguments, again):
        """`ds.shuffle(n)` gives another order in each epoch, so `take` and `skip` after it do not separate anything."""
        result = self.merge([receiver] if name in ("map", "filter", "apply") else [receiver, *arguments])
        result.frame, result.reshuffles = None, receiver.reshuffles
        if name == "cache":
            result.reshuffles = 0
        elif name == "shuffle":
            fixed = keyword(node, "reshuffle_each_iteration")
            fixed = fixed if fixed is not None else node.args[2] if len(node.args) > 2 else None
            result.reshuffles = 0 if isinstance(fixed, ast.Constant) and fixed.value is False else node.lineno
        elif name in ("take", "skip") and receiver.reshuffles and isinstance(node.func.value, ast.Name) and not again:
            cut = self.cuts.setdefault((node.func.value.id, receiver.reshuffles), {})
            complete = len(cut) == 2  # reported already
            cut[name] = node.lineno
            if len(cut) == 2 and not complete:
                self.say("HIGH", "split-changes-each-epoch", max(cut.values()), f"`{node.func.value.id}` is cut with `take` and `skip` after `shuffle` (line {receiver.reshuffles}), and `shuffle` gives a new order each time the data is read, so the model trains on the rows that were held out. "
                         "Pass `reshuffle_each_iteration=False`, or split before the shuffle.")
        return result

    # ---- rules

    def stops_early(self, call):
        """Early stopping in the arguments of a call, also in a dictionary that is passed with `**`."""
        for item in call.keywords:
            given = {item.arg: item.value} if item.arg else self.options.get(getattr(item.value, "id", ""), {})
            for name, value in given.items():
                if name in ("early_stopping_rounds", "early_stopping_round", "od_wait") and not (isinstance(value, ast.Constant) and not value.value):
                    return True
                if name == "callbacks" and re.search(r"early_?stopping", ast.unparse(value), re.I):
                    return True
        return False

    def callbacks_stop(self, node, depth=0):
        """True when one of these callbacks stops early. The last value of a variable counts, then the whole file."""
        if node is None or depth > 4:
            return False
        names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        here = {n for n in names if n in self.lists}
        return stops_inside(node, self.stoppers - here) or any(self.callbacks_stop(self.lists[n], depth + 1) for n in here)

    def check_watched(self, node, chosen, key, cls, stops):
        """Is the test set the one that decides when training stops? XGBoost looks at the last set, LightGBM at each."""
        if not stops:
            return
        if isinstance(chosen, ast.Name) and isinstance(self.lists.get(chosen.id), (ast.List, ast.Tuple)):
            chosen = self.lists[chosen.id]
        sets = chosen.elts if isinstance(chosen, ast.List) and chosen.elts else [chosen]
        sets = sets[-1:] if key == "evals" or cls.startswith("XGB") else sets
        for part in sets:
            value = self.expression(part, again=True)
            if value.test and not value.train:
                self.say("HIGH", "tuned-on-test", node.lineno, f"The test set is passed as `{key}` and decides when training stops or which round is kept, so the final score is the best one of many tries. Split off a validation set for that, and use the test set once.")
                return

    def check_trainer(self, node):
        chosen, settings = keyword(node, "eval_dataset"), keyword(node, "args")
        best = settings is not None and self.expression(settings, again=True).stops
        if chosen is None or not best and "EarlyStopping" not in ast.unparse(node) or "own_split" in self.values:
            return
        while isinstance(chosen, ast.Name) and isinstance(self.lists.get(chosen.id), (ast.Subscript, ast.Call)) and not TEST_NAME.search(chosen.id):
            before, chosen = chosen, self.lists[chosen.id]
            if any(isinstance(n, ast.Name) and n.id == before.id for n in ast.walk(chosen)):
                break
        text = ast.unparse(chosen)
        if isinstance(chosen, ast.Name) and TEST_NAME.search(chosen.id) or re.search(r"\[['\"]test['\"]\]", text) and "train_test_split" not in text:
            self.say("MEDIUM", "tuned-on-test", node.lineno, "The test set is the `eval_dataset`, and the checkpoint with the best result on it is kept, so the reported score is the best of all evaluations. Use a validation set there, and call `evaluate` on the test set once.")

    def severity(self, cls, inner=()):
        classes = {cls, *inner}
        if classes & RESAMPLERS or classes & SUPERVISED:
            return "HIGH"
        return "MEDIUM" if classes & PLAIN else ""

    def fit(self, node, name, receiver, arguments, again):
        cls, data = receiver.cls, arguments[0] if arguments else Value()
        model = bool(MODEL.search(cls)) and cls not in SUPERVISED
        if not again and arguments and receiver.cls not in LOOSE:
            self.check_fit(node, receiver, data, model)
            if cls in SEARCH or cls.endswith("SearchCV"):
                self.check_cross(node, arguments, f"{cls}.fit")
        kind = next((c for c in (cls, *receiver.inner) if c in RESAMPLERS | SUPERVISED), None) or next((c for c in (cls, *receiver.inner) if c in PLAIN), None)
        severity = self.severity(cls, receiver.inner) if not model and cls not in SEARCH else ""
        taint = ((kind, node.lineno, severity),) if severity and not (cls in CONTAINERS and any(MODEL.search(c) for c in receiver.inner)) else ()
        if isinstance(node.func.value, ast.Name) and node.func.value.id in self.values:
            self.values[node.func.value.id].fitted = taint
        if name == "fit":
            return Value(cls=cls, inner=receiver.inner, fitted=taint)
        result = self.merge([data])
        result.taints += taint
        if cls in CONTAINERS:
            result.frame = None
        return result

    def check_fit(self, node, receiver, data, model):
        cls = receiver.cls
        shown = f"`{ast.unparse(node.func)}`" if len(ast.unparse(node.func)) < 40 else f"`{cls}.{last(node.func)}`"
        if data.test and data.train:
            if cls and not model and self.severity(cls, receiver.inner):
                self.say("MEDIUM", "fit-on-train-and-test", node.lineno, f"{shown} learns from training and test rows together, so the test score can be too good. Fit on the training rows only, then call `transform` on the test rows.")
        elif data.test and cls and last(node.func) != "partial_fit" and any(TEST_NAME.search(n.id) for a in node.args[:1] for n in ast.walk(a) if isinstance(n, ast.Name)) and cls not in ("PCA", "KernelPCA", "TruncatedSVD"):
            if model or cls in SEARCH:
                self.say("HIGH", "fit-on-test", node.lineno, f"{shown} trains on the test set. The score on those rows says nothing afterwards. Train on the training rows and keep the test set for one final evaluation.")
            else:
                self.say("MEDIUM" if cls in ENCODERS else "HIGH", "fit-on-test", node.lineno, f"{shown} fits `{cls}` again on the test set, so training and test rows are changed in two different ways. Call `transform` with the object that was fitted on the training rows.")
        for key in ("eval_set", "validation_data"):
            chosen = keyword(node, key)
            if chosen is not None:
                self.check_watched(node, chosen, key, cls, receiver.stops or self.stops_early(node) or self.callbacks_stop(keyword(node, "callbacks")))
        if model and (len(node.args) > 1 or keyword(node, "y") is not None):
            self.check_target(node, node.args[0] if node.args else keyword(node, "X"), node.args[1] if len(node.args) > 1 else keyword(node, "y"))

    def check_target(self, node, features, answers):
        """`X = df` and `y = df["y"]`: the model is fitted on a frame that still has the target."""
        x, y = (self.expression(part, again=True) if part is not None else Value() for part in (features, answers))
        if not y.column or y.lagged or x.frame is None or x.frame != y.frame or x.column or y.column in x.dropped or x.columns is not None and y.column not in x.columns or ("target", y.column) in self.said:
            return
        self.said.add(("target", y.column))
        name = f"`{features.id}`" if isinstance(features, ast.Name) else "the table"
        if x.numbers_only:
            self.say("MEDIUM", "target-in-features", node.lineno, f"{name} holds all number columns of the table, and `{y.column}`, the target, is one of them unless it is text. The model reads the answer then. Drop it by name.")
        else:
            self.say("HIGH", "target-in-features", node.lineno, f"`{y.column}` is the target, and {name} still has that column: it was never dropped. The model reads the answer. Drop it before the split.")

    def judge_taints(self, arguments, line):
        """What was fitted on all rows before the split in this line."""
        for value in arguments:
            for kind, where, severity in value.taints:
                if isinstance(severity, frozenset):  # a group mean: a leak when it is the mean of the target
                    targets = {a.column for a in arguments if a.column} | self.labels
                    if severity & targets:
                        self.say("HIGH", "target-encoding-before-split", where, f"This column holds the {kind} over all rows, and `{next(iter(severity & targets))}` is what the model has to predict: the answers of the test rows are in the training data. Split first (line {line}), then compute it from the training rows.")
                    continue
                effect = "Copies and blends of test rows end up in the training data" if kind in RESAMPLERS or "copying" in kind else \
                    "It has seen the answers of the test rows" if kind in SUPERVISED else "Its statistics include the test rows"
                score = "is" if severity == "HIGH" else "can be"
                if kind == "augmentation":
                    self.say("MEDIUM", "augmentation-before-split", where, f"The rows are augmented before the split (line {line}). If that adds changed copies, a test row has its twin in the training data, and the score is too good. Split first, and augment the training rows only.")
                    continue
                again = "Balance the training rows only, after the split" if kind in RESAMPLERS or "copying" in kind else "Split first, then fit on the training rows, best inside a `Pipeline`"
                self.say(severity, "resampling-before-split" if "SMOTE" in kind or kind in RESAMPLERS or "copying" in kind else "fit-before-split", where,
                         f"{f'`{kind}`' if kind[:1].isupper() else kind.capitalize()} runs on all rows before the split (line {line}). {effect}, so the score {score} too good. {again}.")

    def check_split(self, node, arguments):
        line = node.lineno
        self.judge_taints(arguments, line)
        frames = [(a, getattr(part, "id", "")) for a, part in zip(arguments, node.args) if a.frame is not None]
        for y, _ in frames:
            for x, name in frames:
                if name and name == y.source:  # the whole frame is split, and the columns are chosen later
                    continue
                if y.column and not y.lagged and x is not y and x.frame == y.frame and not x.column and y.column not in x.dropped and (x.columns is None or y.column in x.columns) and (x.dropped or x.columns):
                    self.said.add(("target", y.column))
                    self.say("HIGH", "target-in-features", line, f"`{y.column}` is the target and is still a column of the features: it is not in the list of dropped columns. The model reads the answer. Drop it before the split.")
        lagged = next((a.lagged for a in arguments if a.lagged), 0)
        shuffle = keyword(node, "shuffle")
        shuffled = not (isinstance(shuffle, ast.Constant) and shuffle.value is False)
        if lagged and shuffled and last(node.func) in ("train_test_split", "random_split"):
            self.say("MEDIUM", "random-split-of-time-series", line, f"The features look back in time (line {lagged}), and the split is random, so the model trains on the days around each test day. Split by date, or use `TimeSeriesSplit`.")
        function = last(node.func)
        seed = keyword(node, "random_state", "seed", "generator") or (node.args[1] if function in ("randomSplit",) and len(node.args) > 1 else None)
        starred = any(k.arg is None for k in node.keywords)
        if seed is None and shuffled and not self.seeded and not starred and function != "iterative_train_test_split":
            option = "seed" if function == "randomSplit" or isinstance(node.func, ast.Attribute) else "generator" if function == "random_split" else "random_state"
            self.say("LOW", "split-without-seed", line, f"`{function}` has no `{option}`, so every run tests on other rows and results cannot be compared. Set it, and save the row ids of the test set.")

    def check_cross(self, node, arguments, name):
        for value in arguments:
            for kind, where, severity in value.taints:
                if isinstance(severity, frozenset) or kind == "augmentation":
                    continue
                if where == node.lineno:
                    continue
                self.say(severity, "fit-before-cross-validation", where, f"{f'`{kind}`' if kind[:1].isupper() else kind.capitalize()} runs on all the rows that `{name}` (line {node.lineno}) splits later, so every fold has seen its own test rows. "
                         f"Put it in a `{'imblearn.pipeline.Pipeline' if kind in RESAMPLERS else 'Pipeline'}` with the model and pass that.")

    def check_folds(self, node):
        source = node.iter
        for argument in source.args:
            value = self.expression(argument, again=True)
            self.check_cross(source, [value], "split")


def stops_inside(node, known=()):
    """A callback that ends the training or keeps only the best epoch, written here or behind a known name."""
    for part in ast.walk(node) if node is not None else ():
        if isinstance(part, ast.Call) and (last(part.func) in ("EarlyStopping", "early_stopping") or last(part.func) == "ModelCheckpoint" and is_true(keyword(part, "save_best_only"))):
            watched = keyword(part, "monitor")
            if not (isinstance(watched, ast.Constant) and isinstance(watched.value, str) and not watched.value.startswith("val")):  # monitor="loss" looks at the training rows
                return True
        if isinstance(part, (ast.Name, ast.Attribute)) and last(part) in known:
            return True
    return False


def names_that_stop(tree):
    """Variables and functions that hold such a callback, also through a list."""
    places = [([last(t) for t in (n.targets if isinstance(n, ast.Assign) else [n.target])], n.value) for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign))]
    places += [([n.name], ast.Tuple([r.value for r in ast.walk(n) if isinstance(r, ast.Return) and r.value], ast.Load())) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    places += [([last(n.func.value)], n) for n in ast.walk(tree) if isinstance(n, ast.Call) and last(n.func) == "append" and isinstance(n.func, ast.Attribute)]
    places = [(names, value) for names, value in places if isinstance(value, (ast.Call, ast.List, ast.Tuple, ast.BinOp, ast.IfExp, ast.Name))]
    known, before = set(), -1
    while len(known) > before:
        before = len(known)
        for names, value in places:
            if not (isinstance(value, ast.Call) and last(value.func) in ("fit", "train", "evaluate", "predict")) and stops_inside(value, known):
                known.update(filter(None, names))
    return known


def loops_that_tune(tree):
    """Loops whose variable is a setting of a model that is built inside: [(loop, names)]."""
    result = []
    for loop in ast.walk(tree):
        if not isinstance(loop, (ast.For, ast.AsyncFor)):
            continue
        names = {n.id for n in ast.walk(loop.target) if isinstance(n, ast.Name)}
        used = set()
        for call in [n for part in loop.body for n in ast.walk(part) if isinstance(n, ast.Call)]:
            if MODEL.search(last(call.func)) and last(call.func)[:1].isupper() and last(call.func) not in KNOWN:
                used |= {k.value.id for k in call.keywords if isinstance(k.value, ast.Name) and k.value.id in names and k.arg not in ("random_state", "seed", "n_jobs")}
        if used:
            result.append((loop, used))
    return result


def check_source(tree, add):
    """Runs the rules over a module. Returns True when the code splits data or fits something."""
    imports, modules = {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.name.split(".")[0] for a in node.names)
        if isinstance(node, ast.ImportFrom):
            modules.add((node.module or "").split(".")[0])
            imports.update({(a.asname or a.name): f"{node.module}.{a.name}" for a in node.names})
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    names = {last(c.func) for c in calls}
    deep = modules & {"torch", "tensorflow", "keras", "transformers", "pyspark", "xgboost", "lightgbm"} and names & {"DataLoader", "backward", "fit", "train", "Trainer", "take", "skip"}
    if not (any(is_split(c) for c in calls) or deep or names & (KNOWN | CROSS) or any(MODEL.search(n) and n[:1].isupper() for n in names)):
        return False
    seeded = any(last(c.func) in ("seed", "set_seed", "seed_everything", "manual_seed", "set_config") for c in calls)
    tuning = loops_that_tune(tree)
    stoppers = names_that_stop(tree)

    labels = {k.value.value for c in calls for k in c.keywords if k.arg == "labelCol" and isinstance(k.value, ast.Constant)}
    own_split = names & {"Subset", "SubsetRandomSampler", "SequentialSampler", "random_split"} or any(isinstance(c.func, ast.Attribute) and c.func.attr == "train_test_split" and last(c.func.value) != "model_selection" for c in calls)

    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]:
        flow = Flow(add, seeded, imports, labels, modules)
        if own_split:
            flow.values["own_split"] = Value()
        flow.stoppers = stoppers
        flow.run(scope.body)
        for loop, used in tuning:
            if loop not in scope.body and not any(loop in getattr(p, "body", ()) for p in scope.body if not isinstance(p, (ast.FunctionDef, ast.ClassDef))):
                continue
            test = next((c for part in loop.body for c in ast.walk(part) if isinstance(c, ast.Call) and (last(c.func) == "score" or last(c.func).endswith(("_score", "_error"))) and any(flow.expression(a, again=True).test for a in c.args)), None)
            if test is not None and not any(isinstance(c, ast.Call) and last(c.func) in CROSS for part in loop.body for c in ast.walk(part)):
                add("MEDIUM", "tuned-on-test", test.lineno, f"The loop tries settings (`{'`, `'.join(sorted(used))}`) and scores each one on the test set. The best score is then chosen on that set, so it is too good. Choose with cross-validation on the training rows, and score the winner once.")
    return True
