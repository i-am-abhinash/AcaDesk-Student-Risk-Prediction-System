"""Future academic outcome training; no synthetic data or personal identifiers."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime,timezone

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score, precision_score, recall_score, confusion_matrix
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from logic.academic_cache import FEATURES, year_key
LABELS=["Low","Medium","High"]
TARGET="next_semester_failed_subjects"
FIRST=["avg_attendance","avg_marks","tenth","inter","diploma","consecutive_absences","mid_exam_score","assignment_marks","lab_performance","leave_frequency"]
STANDARD=list(FEATURES)
META=["student_key","observed_at","outcome_at","study_year",TARGET]
MIN_SUPPORT={"train":30,"validation":10,"test":10}
FORMAT=1

def validate_records(data):
    required=set(META+["avg_attendance","avg_marks"])
    if required-set(data.columns):
        raise ValueError("Missing required columns: "+", ".join(sorted(required-set(data.columns))))
    if set(data.columns)-set(META+STANDARD):
        raise ValueError("Unexpected columns. Export only pseudonymized keys, dates, features and actual outcomes.")
    data=data.copy()
    if data["student_key"].isna().any() or data["student_key"].astype(str).str.strip().eq("").any():
        raise ValueError("Missing pseudonymous student key")
    data["student_key"]=data["student_key"].astype(str)
    for col in ("observed_at","outcome_at"):
        data[col]=pd.to_datetime(data[col],errors="raise",utc=True)
    if data[["observed_at","outcome_at"]].isna().any().any():
        raise ValueError("Missing observation/outcome dates")
    now=pd.Timestamp.now(tz="UTC")
    if ((data.outcome_at<=data.observed_at)|(data.outcome_at>now)).any():
        raise ValueError("Outcomes must be observed later than features and already completed")
    if data.duplicated(["student_key","observed_at"]).any():
        raise ValueError("Duplicate student/observation date")
    for col in ("study_year",TARGET):
        data[col]=pd.to_numeric(data[col],errors="raise")
        if data[col].isna().any() or not np.isfinite(data[col]).all() or (data[col]%1!=0).any():
            raise ValueError("Invalid integer field: "+col)
    if (~data.study_year.between(1,4)).any() or (~data[TARGET].between(0,50)).any():
        raise ValueError("Invalid year or actual failed subject count")
    for col in STANDARD:
        if col not in data: data[col]=np.nan
        data[col]=pd.to_numeric(data[col],errors="raise").astype(float)
        cap=10 if col=="cgpa" else (365 if col in {"backlogs","consecutive_absences","leave_frequency"} else 100)
        vals=data[col].dropna()
        if not np.isfinite(vals).all() or not vals.between(0,cap).all():
            raise ValueError("Invalid feature units or range: "+col)
    if data[["avg_attendance","avg_marks"]].notna().sum(axis=1).eq(0).any():
        raise ValueError("Each observation needs attendance or marks")
    data["label"]=np.select([data[TARGET]>=2,data[TARGET]==1],["High","Medium"],default="Low")
    return data.sort_values(["observed_at","student_key"]).reset_index(drop=True)

def split_cohorts(data):
    """Chronological split, exclusive student groups and completed-outcome embargo."""
    first=data.groupby("student_key").observed_at.min()
    dates=sorted(first.unique())
    if len(dates)<3:
        raise ValueError("Need at least three distinct historical student cohorts/dates")
    a=dates[max(1,min(len(dates)-2,int(len(dates)*0.6)))]
    b=dates[max(dates.index(a)+1,min(len(dates)-1,int(len(dates)*0.8)))]
    group=data.student_key.map(first)
    train=data[(group<a)&(data.observed_at<a)&(data.outcome_at<a)]
    val=data[(group>=a)&(group<b)&(data.observed_at>=a)&(data.outcome_at<b)]
    test=data[(group>=b)&(data.observed_at>=b)]
    return train,val,test,{"validation_start":str(a),"test_start":str(b)}

def candidates():
    return {
      "logistic_balanced":LogisticRegression(max_iter=2000,class_weight="balanced",random_state=42),
      "random_forest_balanced":RandomForestClassifier(n_estimators=300,max_depth=9,min_samples_leaf=4,class_weight="balanced_subsample",random_state=42,n_jobs=2),
      "gradient_boosting_balanced":HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=15,l2_regularization=2,class_weight="balanced",random_state=42)
    }

def pipeline(features, model):
    return Pipeline([("prepare",ColumnTransformer([("academic",Pipeline([
        ("impute",SimpleImputer(strategy="median",add_indicator=True,keep_empty_features=True)),
        ("scale",StandardScaler())]),features)],remainder="drop")),("model",model)])

def metrics(y,pred):
    return dict(accuracy=float(accuracy_score(y,pred)),balanced_accuracy=float(balanced_accuracy_score(y,pred)),
        macro_f1=float(f1_score(y,pred,labels=LABELS,average="macro",zero_division=0)),
        macro_precision=float(precision_score(y,pred,labels=LABELS,average="macro",zero_division=0)),
        high_recall=float(recall_score(y,pred,labels=["High"],average="macro",zero_division=0)),
        confusion_matrix=confusion_matrix(y,pred,labels=LABELS).tolist(),
        support={label:int((y==label).sum()) for label in LABELS})

def train_cohort(data, cohort):
    rows=data[data.study_year.eq(1) if cohort=="first_year" else data.study_year.ge(2)]
    train,val,test,cutoffs=split_cohorts(rows)
    for name,part in (("train",train),("validation",val),("test",test)):
        # Count distinct students per class, not repeated rows.
        support=part.groupby("label").student_key.nunique().reindex(LABELS,fill_value=0)
        if (support<MIN_SUPPORT[name]).any():
            raise ValueError(f"{cohort}: insufficient independent students in {name}: {support.to_dict()}")
    requested=FIRST if cohort=="first_year" else STANDARD
    features=[col for col in requested if train[col].notna().any()]
    if len(features)<2:
        raise ValueError("Insufficient measured academic features")
    scores={}
    for name,estimator in candidates().items():
        model=pipeline(features,estimator)
        model.fit(train[features],train.label)
        scores[name]=metrics(val.label,model.predict(val[features]))
    # Select using validation only. Test is never used to tune hyperparameters.
    winner=max(scores,key=lambda k:(scores[k]["macro_f1"],scores[k]["high_recall"]))
    development=pd.concat([train,val],ignore_index=True)
    model=pipeline(features,candidates()[winner])
    model.fit(development[features],development.label)
    baseline=DummyClassifier(strategy="most_frequent").fit(development[features],development.label)
    baseline_score=metrics(test.label,baseline.predict(test[features]))
    heldout=metrics(test.label,model.predict(test[features]))
    passed=heldout["macro_f1"]>baseline_score["macro_f1"] and heldout["balanced_accuracy"]>=0.50 and heldout["high_recall"]>=0.60
    report={"format":FORMAT,"cohort":cohort,"target":TARGET,"label_policy":{"Low":"0","Medium":"1","High":"2 or more"},
        "features":features,"model":winner,"validation_candidates":scores,"test":heldout,"baseline":baseline_score,
        "passed":bool(passed),"cutoffs":cutoffs,"counts":{k:{"rows":len(v),"students":int(v.student_key.nunique())} for k,v in (("train",train),("validation",val),("test",test))},
        "excluded_rows":len(rows)-len(train)-len(val)-len(test),"trained_at":datetime.now(timezone.utc).isoformat()}
    return model,report

def _atomic(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
            tmp=Path(stream.name);stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        if tmp:tmp.unlink(missing_ok=True)

def publish(directory,cohort,model,report):
    """Never replace an accepted model with one that failed the holdout gate."""
    import io,joblib
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    _atomic(directory/f"{cohort}.candidate.json",json.dumps(report,indent=2,allow_nan=False).encode())
    if not report["passed"]:return False
    stream=io.BytesIO();joblib.dump(model,stream,compress=3);blob=stream.getvalue()
    digest=hashlib.sha256(blob).hexdigest()
    # Manifest is the atomic pointer; previous artifacts remain usable if write fails.
    _atomic(directory/f"{cohort}-{digest}.pkl",blob)
    _atomic(directory/f"{cohort}.json",json.dumps(dict(report,sha256=digest),indent=2,allow_nan=False).encode())
    return True
