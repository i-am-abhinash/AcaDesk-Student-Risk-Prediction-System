"""Independent external validation after development on Portugal and UK.

Use only public, licensed academic credit data. No institution-private records.
Spain remains completely held out during all model and threshold decisions.
"""
import argparse
import io
import json
from pathlib import Path
import zipfile
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score,balanced_accuracy_score,f1_score,recall_score,roc_auc_score,confusion_matrix
from scripts.train_portable_model import UCI,OU,download,portugal,uk,train_model
from logic.portable_model import TARGET,FEATURE

RECORD="https://zenodo.org/api/records/17239943"
COLS=["dni_hash","tit_hash","caca","cred_mat_sem_a","cred_sup_sem_a","cred_mat_sem_b","cred_sup_sem_b","cred_ptes_acta"]

def spain(local=None):
    import gzip
    import re
    def read_csv(raw):
        return pd.read_csv(io.BytesIO(raw),sep=None,engine="python",usecols=lambda col:col.strip().lower() in COLS).rename(columns=lambda col:col.strip().lower())
    def read_file(name,raw):
        if zipfile.is_zipfile(io.BytesIO(raw)):
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                return [frame for member in z.namelist() if not member.endswith("/") and re.search(r"\.csv(?:\.gz)?$",member,re.I)
                        for frame in read_file(member,z.read(member))]
        if name.lower().endswith(".gz"):
            return read_file(name[:-3],gzip.decompress(raw))
        if name.lower().endswith(".csv"):
            try:
                frame=read_csv(raw)
                if set(COLS)<=set(frame.columns):
                    return [frame[COLS]]
            except (ValueError,UnicodeError,pd.errors.ParserError):
                pass
        return []
    frames=[]
    if local:
        path=Path(local)
        frames=read_file(path.name,path.read_bytes())
    else:
        record=json.loads(download(RECORD,2_000_000))
        license=record["metadata"].get("license",{})
        if isinstance(license,dict):license=license.get("id","")
        if str(license).lower() not in {"cc-by-4.0","cc-by"}:
            raise ValueError("Dataset reuse license not confirmed")
        files=record.get("files",[])
        print("Source files:",[(f["key"],f.get("size")) for f in files],flush=True)
        for f in files:
            name=f["key"]
            if not re.search(r"\.(csv|zip|gz)$",name,re.I):continue
            url=f["links"].get("self") or f["links"].get("download")
            if not url:continue
            print("Reading",name,flush=True)
            frames.extend(read_file(name,download(url,250_000_000)))
    if not frames:raise ValueError("No compatible public semester credit records found")
    df=pd.concat(frames,ignore_index=True).dropna(subset=COLS)
    # Academic year can be text such as 2018/19; preserve it as an opaque key.
    df["caca"]=df["caca"].astype(str).str.strip()
    for c in COLS[3:]:
        df[c]=pd.to_numeric(df[c].astype(str).str.strip().str.replace(",",".",regex=False),errors="coerce")
    print("Numeric missing counts:",{c:int(df[c].isna().sum()) for c in COLS[3:]},flush=True)
    df=df.dropna(subset=COLS)
    print("Academic years available:",sorted(df.caca.unique().tolist()),flush=True)
    # Student-degree-year credit totals repeat per enrolled course.
    df=df.drop_duplicates()
    ambiguous=df.groupby(["dni_hash","caca"]).size()
    good=ambiguous[ambiguous.eq(1)].index
    df=df.set_index(["dni_hash","caca"]).loc[good].reset_index()
    a,b,c,d=[df[x] for x in COLS[3:7]]
    good=(a>0)&(c>0)&b.between(0,a)&d.between(0,c)&df.cred_ptes_acta.eq(0)
    df=df[good].copy()
    df["x"]=df.cred_sup_sem_a/df.cred_mat_sem_a
    df["y"]=(df.cred_sup_sem_b<df.cred_mat_sem_b).astype(int)
    df=df.sort_values("caca").drop_duplicates("dni_hash",keep="first")
    return pd.DataFrame({"institution":"Spain_UPV","student":df.dni_hash.astype(str),"x":df.x,"y":df.y})

def assess(y,p,threshold,baseline):
    pred=(p>=threshold).astype(int)
    base=np.full(len(y),baseline)
    balanced=float(balanced_accuracy_score(y,pred));recall=float(recall_score(y,pred,zero_division=0))
    f1=float(f1_score(y,pred,average="macro",zero_division=0));base_f1=float(f1_score(y,base,average="macro",zero_division=0))
    return {"test_students":len(y),"positive":int(y.sum()),"accuracy":float(accuracy_score(y,pred)),
        "balanced_accuracy":balanced,"incomplete_recall":recall,"macro_f1":f1,
        "baseline_accuracy":float(accuracy_score(y,base)),"baseline_macro_f1":base_f1,
        "roc_auc":float(roc_auc_score(y,p)),"confusion_matrix":confusion_matrix(y,pred,labels=[0,1]).tolist(),
        "passed":bool(balanced>=.55 and recall>=.60 and f1>base_f1)}

def candidates():
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from xgboost import XGBClassifier
    return {
        "logistic_baseline":lambda:LogisticRegression(C=1,max_iter=1000,random_state=42),
        "random_forest_shallow":lambda:RandomForestClassifier(n_estimators=300,max_depth=3,min_samples_leaf=30,max_features=1.0,random_state=42,n_jobs=2),
        "random_forest_regularized":lambda:RandomForestClassifier(n_estimators=400,max_depth=5,min_samples_leaf=50,max_features=1.0,random_state=42,n_jobs=2),
        "xgboost_shallow":lambda:XGBClassifier(n_estimators=150,max_depth=2,learning_rate=.04,min_child_weight=15,reg_lambda=5,subsample=.85,colsample_bytree=1,monotone_constraints=(-1,),random_state=42,n_jobs=2,eval_metric="logloss"),
        "xgboost_regularized":lambda:XGBClassifier(n_estimators=220,max_depth=3,learning_rate=.03,min_child_weight=20,reg_lambda=10,subsample=.9,colsample_bytree=1,monotone_constraints=(-1,),random_state=42,n_jobs=2,eval_metric="logloss")
    }

def fit(factory,data):
    counts=data.groupby(["institution","y"]).y.transform("size")
    weight=(1/counts).to_numpy(copy=True)
    weight/=weight.mean()
    return factory().fit(data[["x"]],data.y,sample_weight=weight)

def validate(dev,external):
    """Select model and threshold on the two development institutions only."""
    if dev.duplicated(["institution","student"]).any() or external.duplicated(["institution","student"]).any():
        raise ValueError("Duplicate student")
    if not dev.x.between(0,1).all() or not external.x.between(0,1).all():
        raise ValueError("Invalid normalized completion rate")
    if set(dev.institution)&set(external.institution):
        raise ValueError("External institution leaked into development")
    if min(external.y.value_counts().reindex([0,1],fill_value=0))<20:
        raise ValueError("Insufficient external independent outcomes")
    comparison=[]
    factories=candidates()
    for name,factory in factories.items():
        held=[]
        for site in sorted(dev.institution.unique()):
            train=dev[dev.institution.ne(site)]
            test=dev[dev.institution.eq(site)]
            model=fit(factory,train)
            held.append((site,test.y,model.predict_proba(test[["x"]])[:,1],int(train.y.mode().iloc[0])))
        options=[]
        for threshold in np.arange(.20,.71,.025):
            folds=[dict(assess(y,p,float(threshold),base),held_out=site) for site,y,p,base in held]
            options.append((float(threshold),folds))
        threshold,folds=max(options,key=lambda item:(all(x["passed"] for x in item[1]),
            min(x["balanced_accuracy"] for x in item[1]),min(x["incomplete_recall"] for x in item[1])))
        comparison.append({"model":name,"threshold":threshold,"development_folds":folds,
                           "all_development_passed":all(f["passed"] for f in folds),
                           "worst_site_balanced_accuracy":min(f["balanced_accuracy"] for f in folds),
                           "worst_site_recall":min(f["incomplete_recall"] for f in folds)})
    selected=max(comparison,key=lambda item:(item["all_development_passed"],item["worst_site_balanced_accuracy"],item["worst_site_recall"]))
    # Fit the selected model once on development data, then open Spain outcomes.
    model=fit(factories[selected["model"]],dev)
    threshold=selected["threshold"]
    report=assess(external.y,model.predict_proba(external[["x"]])[:,1],threshold,int(dev.y.mode().iloc[0]))
    # Export an exact lookup table only at the distinct representable ratios
    # is insufficient for arbitrary credits. Instead serialize tree thresholds
    # and leaf outputs, or keep native model format; no production auto-release.
    return {"format":3,"target":TARGET,"feature":FEATURE,"model":selected["model"],"threshold":threshold,
        "development_students":len(dev),"comparison":comparison,
        "external_test":dict(report,held_out="Spain_UPV"),"passed":bool(report["passed"] and selected["all_development_passed"]),
        "sources":["UCI 697, DOI 10.24432/C5MC89","OULAD, DOI 10.1038/sdata.2017.171","UPV dataset DOI 10.5281/zenodo.17239943"],
        "limitations":["Development folds used for model and threshold selection; not independent tests.",
        "Spain is untouched during model/threshold selection and fitting.","Credits and course counts normalized as completion fractions.",
        "Only observed subsequent enrollment; varying horizons; no stage-specific or India-specific guarantee.",
        "Only one comparable input across sites, not the full AcaDesk feature set. Class-balanced estimates are uncalibrated.",
        "Research candidate only; production artifact not automatically installed."]},model

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--spain-zip");p.add_argument("--output",default="portable_external_candidate.json");args=p.parse_args()
    dev=pd.concat([portugal(download(UCI,10_000_000)),uk(download(OU,100_000_000))],ignore_index=True)
    ext=spain(args.spain_zip)
    result,model=validate(dev,ext)
    Path(args.output).write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf-8")
    print("EXTERNAL_RESULT "+json.dumps(result,sort_keys=True,allow_nan=False),flush=True)
    if result["passed"]:
        import joblib
        joblib.dump(model,Path(args.output).with_suffix(".pkl"),compress=3)

if __name__=="__main__":main()
