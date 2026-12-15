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
    if local:
        raw=Path(local).read_bytes()
    else:
        record=json.loads(download(RECORD,2_000_000))
        metadata=record["metadata"]
        license=metadata.get("license",{})
        if isinstance(license,dict):license=license.get("id","")
        if str(license).lower() not in {"cc-by-4.0","cc-by"}:
            raise ValueError("Dataset reuse license not confirmed")
        files=[f for f in record["files"] if f["key"].lower().endswith(".zip")]
        if len(files)!=1:raise ValueError("Expected one source archive")
        raw=download(files[0]["links"]["self"],200_000_000)
    frames=[]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in z.namelist():
            if name.rsplit("/",1)[-1].lower() not in {"dataset_2018.csv","dataset_2021.csv","dataset_2022.csv"}:continue
            with z.open(name) as stream:
                df=pd.read_csv(stream,sep=None,engine="python",usecols=COLS)
            frames.append(df)
    if len(frames)!=3:raise ValueError("Missing source academic years")
    df=pd.concat(frames,ignore_index=True).dropna(subset=COLS)
    for c in COLS[2:]:df[c]=pd.to_numeric(df[c],errors="coerce")
    df=df.dropna(subset=COLS)
    # The annual credit totals are repeated per enrolled course; use unique
    # student-degree-year records, reject conflicting values and dual programs.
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

def validate(dev,external):
    # Only development institutions inform the threshold.
    # The previous v1 transfer test is now development evidence, not a fresh test.
    held=[]
    for site in sorted(dev.institution.unique()):
        train=dev[dev.institution.ne(site)];test=dev[dev.institution.eq(site)]
        model=train_model(train)
        held.append((site,test.y,model.predict_proba(test[["x"]])[:,1],int(train.y.mode().iloc[0])))
    options=[]
    for threshold in np.arange(.20,.71,.025):
        folds=[dict(assess(y,p,threshold,base),held_out=site) for site,y,p,base in held]
        options.append((float(threshold),folds))
    threshold,folds=max(options,key=lambda item:(all(x["passed"] for x in item[1]),
        min(x["balanced_accuracy"] for x in item[1]),min(x["incomplete_recall"] for x in item[1])))
    model=train_model(dev)
    if min(external.y.value_counts().reindex([0,1],fill_value=0))<20:
        raise ValueError("Insufficient independent external outcomes")
    report=assess(external.y,model.predict_proba(external[["x"]])[:,1],threshold,int(dev.y.mode().iloc[0]))
    return {"format":2,"target":TARGET,"feature":FEATURE,"model":"balanced_logistic","threshold":threshold,
        "intercept":float(model.intercept_[0]),"coefficient":float(model.coef_[0][0]),
        "development_students":len(dev),"development_folds":folds,
        "external_test":dict(report,held_out="Spain_UPV"),"passed":bool(report["passed"] and all(x["passed"] for x in folds)),
        "sources":["UCI 697, DOI 10.24432/C5MC89","OULAD, DOI 10.1038/sdata.2017.171","UPV dataset DOI 10.5281/zenodo.17239943"],
        "limitations":["Development folds used for threshold selection; not independent tests.",
        "Spain is untouched during threshold selection and training.","Credits and course counts normalized as completion fractions.",
        "Only observed next enrollments, different horizons and program levels; no stage-specific guarantee.",
        "No India-specific test and no local college training. Model score uncalibrated. Candidate not automatically released."]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--spain-zip");p.add_argument("--output",default="portable_external_candidate.json");args=p.parse_args()
    dev=pd.concat([portugal(download(UCI,10_000_000)),uk(download(OU,100_000_000))],ignore_index=True)
    ext=spain(args.spain_zip)
    result=validate(dev,ext)
    Path(args.output).write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf-8")
    print("EXTERNAL_RESULT "+json.dumps(result,sort_keys=True,allow_nan=False))

if __name__=="__main__":main()
