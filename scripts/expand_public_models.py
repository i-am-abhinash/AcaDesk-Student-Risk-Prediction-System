"""Multi-site public-data experiment, with a new independent first-year site.

The prior Spain result is development evidence, not a fresh test. All model
selection uses Portugal, UK and UPV. Canary Islands is reserved for testing.
No private ERP records, synthetic students, demographic fields or student IDs
are persisted. The target is incomplete subsequent observed enrollment.
"""
import argparse
import io
import json
from pathlib import Path
import zipfile
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from xgboost import XGBClassifier
from catboost import CatBoostClassifier
from scripts.train_portable_model import UCI,OU,download,portugal,uk
from scripts.validate_portable_spain import spain,assess

DRYAD="https://datadryad.org/api/v2/datasets/doi%3A10.5061%2Fdryad.69p8cz99z/download"
MODELS={
    "logistic":lambda:LogisticRegression(max_iter=1000,random_state=42),
    "random_forest":lambda:RandomForestClassifier(n_estimators=300,max_depth=4,min_samples_leaf=40,max_features=1.0,n_jobs=2,random_state=42),
    "xgboost":lambda:XGBClassifier(n_estimators=150,max_depth=2,learning_rate=.04,min_child_weight=20,reg_lambda=8,monotone_constraints=(-1,),n_jobs=2,random_state=42,eval_metric="logloss"),
    "catboost":lambda:CatBoostClassifier(iterations=160,depth=3,learning_rate=.04,l2_leaf_reg=8,monotone_constraints=[-1],verbose=False,thread_count=2,random_seed=42,allow_writing_files=False)
}
# Fixed candidate blend weights, never chosen from external outcomes.
BLENDS={"equal_ensemble":{"random_forest":1/3,"xgboost":1/3,"catboost":1/3},
        "logistic_tree_ensemble":{"logistic":.5,"random_forest":.15,"xgboost":.2,"catboost":.15}}

def canary(raw):
    """Read only six documented subject blocks, not IDs or demographics."""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files=[n for n in archive.namelist() if n.lower().endswith(".xlsx")]
        if len(files)!=1:raise ValueError("Expected one documented Canary workbook")
        content=archive.read(files[0])
    # The published README specifies rows = students, columns C:Z =
    # six repeating groups [semester, subject type, attendance, final mark].
    df=pd.read_excel(io.BytesIO(content),header=None,usecols="C:Z")
    if df.shape[1]!=24:raise ValueError("Unexpected subject layout")
    rows=[]; invalid=0; students=0
    for i,row in enumerate(df.itertuples(index=False,name=None)):
        terms={1:[],2:[]}
        for j in range(0,24,4):
            term,kind,attendance,mark=row[j:j+4]
            if pd.isna(term) or str(term).strip().lower() in {"n/a","na","-",""}:
                continue
            try:
                t=float(term);m=float(mark);a=float(attendance) if not pd.isna(attendance) else np.nan
            except (TypeError,ValueError):
                continue
            if t not in (1,2):continue
            if not np.isfinite(m) or not 0<=m<=10:
                invalid+=1;continue
            terms[int(t)].append((m,a if np.isfinite(a) and 0<=a<=100 else np.nan))
        if any(terms.values()):students+=1
        if not all(terms.values()):continue
        marks=[m for m,a in terms[1]]
        follow=[m for m,a in terms[2]]
        att=[a for m,a in terms[1] if np.isfinite(a)]
        rows.append({"institution":"Spain_Canary_UEC","student":str(i),
                     "x":float(np.mean(np.array(marks)>=5)),"y":int(any(m<5 for m in follow)),
                     "avg_attendance":float(np.mean(att)) if att else np.nan,
                     "normalized_term_grade":float(np.mean(marks)*10)})
    if students!=116:raise ValueError(f"Expected 116 students, got {students}; inspect workbook layout")
    if invalid:raise ValueError("Some enrolled marks were invalid; resolve before evaluating")
    data=pd.DataFrame(rows)
    if len(data)==0 or min(data.y.value_counts().reindex([0,1],fill_value=0))<10:
        raise ValueError("Insufficient paired Canary outcomes")
    return data

def fit(name,train):
    counts=train.groupby(["institution","y"]).y.transform("size")
    weight=(1/counts).to_numpy(copy=True)
    weight/=weight.mean()
    return MODELS[name]().fit(train[["x"]],train.y,sample_weight=weight)

def probabilities(models,test):
    out={k:m.predict_proba(test[["x"]])[:,1] for k,m in models.items()}
    for name,blend in BLENDS.items():
        out[name]=sum(w*out[k] for k,w in blend.items())
    return out

def develop(data):
    if data.duplicated(["institution","student"]).any() or not data.x.between(0,1).all():
        raise ValueError("Invalid canonical records")
    sites=sorted(data.institution.unique())
    if len(sites)!=3:raise ValueError("Three development institutions required")
    held=[]
    for site in sites:
        train=data[data.institution.ne(site)];test=data[data.institution.eq(site)]
        if min(test.y.value_counts().reindex([0,1],fill_value=0))<20:raise ValueError("Insufficient site support")
        held.append((site,test.y,probabilities({k:fit(k,train) for k in MODELS},test),int(train.y.mode().iloc[0])))
    comparison=[]
    for name in list(MODELS)+list(BLENDS):
        options=[]
        for threshold in np.arange(.15,.751,.025):
            folds=[dict(assess(y,p[name],float(threshold),base),held_out=site) for site,y,p,base in held]
            options.append({"model":name,"threshold":float(threshold),"folds":folds,
                "all_passed":all(f["passed"] for f in folds),
                "worst_balanced_accuracy":min(f["balanced_accuracy"] for f in folds),
                "worst_recall":min(f["incomplete_recall"] for f in folds)})
        comparison.append(max(options,key=ranking))
    return max(comparison,key=ranking),comparison

def ranking(r):
    return (r["all_passed"],r["worst_balanced_accuracy"],r["worst_recall"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--spain-zip")
    p.add_argument("--canary-zip")
    p.add_argument("--output",default="expanded_public_report.json")
    args=p.parse_args()
    data=pd.concat([portugal(download(UCI,10_000_000)),uk(download(OU,100_000_000)),spain(args.spain_zip)],ignore_index=True)
    selected,comparison=develop(data)
    report={"development_students":len(data),"site_counts":{k:int(v) for k,v in data.institution.value_counts().items()},
            "selected":selected,"comparison":comparison,"external_test":None,"passed":False,
            "sources":["UCI 697, DOI 10.24432/C5MC89","OULAD, DOI 10.1038/sdata.2017.171","UPV, DOI 10.5281/zenodo.17239943",
                       "UEC, DOI 10.5061/dryad.69p8cz99z"],
            "limitations":["Three development sites used for selection; previous Spain results are not independent.",
                "One compatible feature: completed-period unit/credit pass fraction. Not a full-feature AcaDesk model.",
                "UK presentation horizon differs from semesters; Canary covers only observed subjects.",
                "No calibrated probabilities or India-specific evidence. Canary small sample; not universal approval.",
                "No production artifact exported."]}
    print("DEVELOPMENT_RESULT "+json.dumps(report,allow_nan=False,sort_keys=True),flush=True)
    Path(args.output).write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    # External data opened only after model selection. Preserve development result
    # if the independent public download or schema check fails.
    try:
        external=canary(Path(args.canary_zip).read_bytes() if args.canary_zip else download(DRYAD,10_000_000))
        models={k:fit(k,data) for k in MODELS}
        score=probabilities(models,external)[selected["model"]]
        result=assess(external.y,score,selected["threshold"],int(data.y.mode().iloc[0]))
        report["external_test"]=dict(result,held_out="Spain_Canary_UEC")
        report["passed"]=bool(selected["all_passed"] and result["passed"])
        report["external_feature_coverage"]={"attendance":int(external.avg_attendance.notna().sum()),
                                             "term_grade":int(external.normalized_term_grade.notna().sum())}
    except Exception as exc:
        report["external_error"]=f"{type(exc).__name__}: {exc}"
    Path(args.output).write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print("EXPANDED_RESULT "+json.dumps(report,allow_nan=False,sort_keys=True),flush=True)

if __name__=="__main__":main()
