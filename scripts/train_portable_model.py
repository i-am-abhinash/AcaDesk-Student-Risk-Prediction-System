"""Train and evaluate the same public-data model across independent institutions.

No login, ERP credentials, or private college data needed. Downloads public data
to memory; writes only an aggregate JSON report/model. Fail-closed on missing source.
"""
import argparse
import io
import json
import os
from pathlib import Path
import urllib.request
import zipfile
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.dummy import DummyClassifier
from sklearn.metrics import accuracy_score,balanced_accuracy_score,f1_score,recall_score,confusion_matrix,roc_auc_score
from logic.portable_model import TARGET,FEATURE

UCI="https://archive.ics.uci.edu/static/public/697/predict%2Bstudents%2Bdropout%2Band%2Bacademic%2Bsuccess.zip"
OU="https://archive.ics.uci.edu/static/public/349/open%2Buniversity%2Blearning%2Banalytics%2Bdataset.zip"

def download(url,max_bytes):
    with urllib.request.urlopen(url,timeout=100) as response:
        raw=response.read(max_bytes+1)
    if len(raw)>max_bytes:raise ValueError("Download exceeds limit")
    return raw

def csv_member(archive,name,**kwargs):
    matches=[n for n in archive.namelist() if n.rsplit("/",1)[-1]==name]
    if len(matches)!=1:raise ValueError("Expected exactly one "+name)
    with archive.open(matches[0]) as stream:return pd.read_csv(stream,**kwargs)

def portugal(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        df=csv_member(z,"data.csv",sep=";")
    if len(df)!=4424:raise ValueError("Unexpected UCI 697 record count")
    e1,p1,e2,p2=[pd.to_numeric(df[f"Curricular units {s} sem ({k})"],errors="raise") for s,k in
                [("1st","enrolled"),("1st","approved"),("2nd","enrolled"),("2nd","approved")]]
    valid=(e1>0)&(e2>0)&p1.between(0,e1)&p2.between(0,e2)
    # Excludes no-followup enrollment; does not infer withdrawal/dropout.
    return pd.DataFrame({"institution":"Portugal_IPP","student":df.index.astype(str),"x":p1/e1,"y":(p2<e2).astype(int)})[valid]

def uk(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        # The full archive includes engagement data; only outcome fields are read.
        df=csv_member(z,"studentInfo.csv",usecols=["id_student","code_module","code_presentation","final_result"])
    if len(df)!=32593:raise ValueError("Unexpected OULAD record count")
    if df.duplicated(["id_student","code_module","code_presentation"]).any():raise ValueError("Duplicate registration")
    if not set(df.final_result)<= {"Pass","Distinction","Fail","Withdrawn"}:raise ValueError("Unexpected outcome")
    df["passed"]=df.final_result.isin(["Pass","Distinction"]).astype(int)
    grouped=df.groupby(["id_student","code_presentation"]).passed.agg(["sum","count"]).reset_index()
    rows=[]
    # A full year between same-month presentations avoids overlapping modules.
    # At most one observation pair per student; earlier outcomes are finalized.
    for a,b in [("2013B","2014B"),("2013J","2014J")]:
        first=grouped[grouped.code_presentation.eq(a)].set_index("id_student")
        later=grouped[grouped.code_presentation.eq(b)].set_index("id_student")
        pairs=first.join(later,lsuffix="_prior",rsuffix="_next",how="inner")
        for key,row in pairs.iterrows():
            rows.append({"institution":"UK_OpenUniversity","student":str(key),"x":row.sum_prior/row.count_prior,
                         "y":int(row.sum_next<row.count_next)})
    return pd.DataFrame(rows).drop_duplicates("student",keep="first")

def train_model(df):
    x=df[["x"]];y=df.y
    # Equal total weight per institution to prevent the largest source dominating.
    size=df.groupby("institution").institution.transform("size")
    weight=(1/size).to_numpy()
    # Balance the binary classes within each site without duplicating students.
    counts=df.groupby(["institution","y"]).y.transform("size")
    weight=(1/counts).to_numpy()
    weight=weight/weight.mean()
    model=LogisticRegression(C=1.0,max_iter=1000,random_state=42)
    model.fit(x,y,sample_weight=weight)
    return model

def evaluate(df):
    sites=sorted(df.institution.unique())
    if len(sites)<2:raise ValueError("At least two independent institutions required")
    if df.duplicated(["institution","student"]).any():raise ValueError("Repeated student observation")
    if not df.x.between(0,1).all() or set(df.y)!={0,1}:raise ValueError("Invalid canonical records")
    folds=[]
    for site in sites:
        train=df[df.institution.ne(site)]
        test=df[df.institution.eq(site)]
        if min(test.y.value_counts().reindex([0,1],fill_value=0))<20 or min(train.y.value_counts().reindex([0,1],fill_value=0))<20:
            raise ValueError("Insufficient independent outcomes in "+site)
        model=train_model(train)
        y=test.y;p=model.predict_proba(test[["x"]])[:,1];pred=(p>=0.5).astype(int)
        base=DummyClassifier(strategy="most_frequent").fit(train[["x"]],train.y).predict(test[["x"]])
        balanced=float(balanced_accuracy_score(y,pred));recall=float(recall_score(y,pred,zero_division=0))
        f1=float(f1_score(y,pred,average="macro",zero_division=0));base_f1=float(f1_score(y,base,average="macro",zero_division=0))
        folds.append({"held_out":site,"training_sites":sorted(train.institution.unique()),"test_students":len(test),
            "positive":int(y.sum()),"accuracy":float(accuracy_score(y,pred)),"balanced_accuracy":balanced,
            "macro_f1":f1,"incomplete_recall":recall,"roc_auc":float(roc_auc_score(y,p)),
            "baseline_accuracy":float(accuracy_score(y,base)),"baseline_macro_f1":base_f1,
            "confusion_matrix":confusion_matrix(y,pred,labels=[0,1]).tolist(),
            "passed":bool(balanced>=0.55 and recall>=0.50 and f1>base_f1)})
    final=train_model(df)
    report={"format":1,"target":TARGET,"feature":FEATURE,"model":"balanced_logistic",
            "intercept":float(final.intercept_[0]),"coefficient":float(final.coef_[0][0]),
            "passed":all(f["passed"] for f in folds),"transfer_tests":folds,"training_students":len(df),
            "source_counts":{k:int(v) for k,v in df.institution.value_counts().items()},
            "sources":["UCI 697 Realinho et al. DOI 10.24432/C5MC89 (CC BY 4.0)",
                       "OULAD Kuzilek et al. DOI 10.1038/sdata.2017.171 (CC BY 4.0)"],
            "limitations":["UCI first-to-second semester; OULAD same-month presentations one year apart; not a fixed horizon.",
              "Only students with both periods observed. Not dropout prediction.",
              "Course/unit completion rates are not marks, GPA, or cumulative backlogs.",
              "No stage-specific validation in OULAD. Scores are class-balanced, uncalibrated estimates.",
              "Leave-one-institution-out evaluates the training procedure, not the refit artifact at a third institution."]}
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uci-zip");parser.add_argument("--oulad-zip")
    parser.add_argument("--output",default="portable_candidate.json")
    args=parser.parse_args()
    a=portugal(Path(args.uci_zip).read_bytes() if args.uci_zip else download(UCI,10_000_000))
    b=uk(Path(args.oulad_zip).read_bytes() if args.oulad_zip else download(OU,100_000_000))
    report=evaluate(pd.concat([a,b],ignore_index=True))
    Path(args.output).write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print("PORTABLE_RESULT "+json.dumps(report,sort_keys=True,allow_nan=False))

if __name__=="__main__":main()
