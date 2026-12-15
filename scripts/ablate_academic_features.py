"""Real-data feature ablation: Portuguese higher-education cohort only.

The external UK/Spain cohort does not expose these equivalent grade indicators.
No attendance, SGPA or trends are fabricated. No production model is exported.
"""
import io
import json
import zipfile
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score,balanced_accuracy_score,f1_score,recall_score,roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from xgboost import XGBClassifier
from scripts.train_portable_model import UCI,download,csv_member

def load_data():
    with zipfile.ZipFile(io.BytesIO(download(UCI,10_000_000))) as z:
        df=csv_member(z,"data.csv",sep=";")
    e1,p1,e2,p2=[pd.to_numeric(df[f"Curricular units {s} sem ({k})"],errors="raise") for s,k in
                [("1st","enrolled"),("1st","approved"),("2nd","enrolled"),("2nd","approved")]]
    valid=(e1>0)&(e2>0)&p1.between(0,e1)&p2.between(0,e2)
    term=pd.to_numeric(df["Curricular units 1st sem (grade)"],errors="coerce")
    prior=pd.to_numeric(df["Previous qualification (grade)"],errors="coerce")
    # Normalized actual grade scales; neither is relabeled as Indian CGPA or SSC marks.
    # Zero term grade with no approved units may indicate no grade; leave missing.
    term=term.where(term.between(0,20)&~((term==0)&(p1==0)))
    prior=prior.where(prior.between(0,200))
    X=pd.DataFrame({"pass_percentage":100*p1/e1,"normalized_term_grade":5*term,"normalized_prior_grade":prior/2})[valid]
    y=(p2<e2).astype(int)[valid]
    return X,y

def factories():
    return {"logistic":lambda:LogisticRegression(class_weight="balanced",max_iter=2000,random_state=42),
            "random_forest":lambda:RandomForestClassifier(n_estimators=300,max_depth=6,min_samples_leaf=15,class_weight="balanced",n_jobs=2,random_state=42),
            "xgboost":lambda:XGBClassifier(n_estimators=160,max_depth=3,learning_rate=.04,min_child_weight=10,reg_lambda=5,subsample=.9,eval_metric="logloss",n_jobs=2,random_state=42)}

def fit(name,cols,X,y):
    pipeline=make_pipeline(SimpleImputer(strategy="median",add_indicator=True),factories()[name]())
    counts=y.value_counts()
    weights=y.map({k:len(y)/(len(counts)*v) for k,v in counts.items()}).to_numpy(copy=True)
    kwargs={"xgbclassifier__sample_weight":weights} if name=="xgboost" else {}
    return pipeline.fit(X[cols],y,**kwargs)

def score(y,prob,threshold):
    pred=(prob>=threshold).astype(int)
    return {"accuracy":float(accuracy_score(y,pred)),"balanced_accuracy":float(balanced_accuracy_score(y,pred)),
            "macro_f1":float(f1_score(y,pred,average="macro",zero_division=0)),
            "incomplete_recall":float(recall_score(y,pred,zero_division=0)),"roc_auc":float(roc_auc_score(y,prob))}

def main():
    X,y=load_data()
    dev,test,dy,ty=train_test_split(X,y,test_size=.2,random_state=42,stratify=y)
    train,val,train_y,val_y=train_test_split(dev,dy,test_size=.25,random_state=42,stratify=dy)
    groups={"pass_only":["pass_percentage"],"all_available":list(X.columns)}
    groups.update({"without_"+k:[x for x in X.columns if x!=k] for k in X.columns})
    results=[]
    for name in factories():
        for group,cols in groups.items():
            model=fit(name,cols,train,train_y)
            p=model.predict_proba(val[cols])[:,1]
            best=max((dict(score(val_y,p,float(t)),threshold=float(t)) for t in np.arange(.25,.76,.05)),
                     key=lambda r:(r["incomplete_recall"]>=.60,r["balanced_accuracy"],r["macro_f1"]))
            results.append(dict(best,model=name,group=group,features=cols))
    # Final test is never used for ablation or threshold choices.
    selected=max(results,key=lambda r:(r["incomplete_recall"]>=.60,r["balanced_accuracy"],r["macro_f1"]))
    model=fit(selected["model"],selected["features"],dev,dy)
    heldout=score(ty,model.predict_proba(test[selected["features"]])[:,1],selected["threshold"])
    report={"source":"UCI 697, DOI 10.24432/C5MC89 (CC BY 4.0)","students":len(X),"test_students":len(test),
            "validation_results":results,"selected":selected,"heldout":heldout,
            "target":"at least one enrolled second-semester unit not passed",
            "limitations":["Single Portuguese institution, random student holdout; no chronological cohort dates.",
            "Only three verified feature groups: subject pass rate, normalized prior-term grade and previous qualification grade.",
            "No real attendance, SGPA, cumulative backlogs or longitudinal trend data in this experiment.",
            "No production release or cross-institution accuracy claim."]}
    print("ABLATION_RESULT "+json.dumps(report,allow_nan=False,sort_keys=True),flush=True)
    with open("academic_ablation.json","w") as f:json.dump(report,f,indent=2,allow_nan=False)

if __name__=="__main__":main()
