"""Research-only real public dataset; never installs a production AcaDesk model."""
import json
import sys
import urllib.request
import zipfile
import io
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score,balanced_accuracy_score,f1_score,recall_score
from sklearn.dummy import DummyClassifier
from logic.real_training import candidates,pipeline

URL="https://archive.ics.uci.edu/static/public/697/predict%2Bstudents%2Bdropout%2Band%2Bacademic%2Bsuccess.zip"

def main():
    if len(sys.argv)>1:
        df=pd.read_csv(sys.argv[1],sep=";")
    else:
        with urllib.request.urlopen(URL,timeout=30) as response:
            raw=response.read(10_000_000)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            member=next(n for n in archive.namelist() if n.endswith("data.csv"))
            df=pd.read_csv(archive.open(member),sep=";")
    if len(df)!=4424 or set(df.Target)!={"Dropout","Enrolled","Graduate"}:
        raise ValueError("Unexpected UCI 697 dataset version")
    # Only academic information known by the first-semester endpoint; no demographic attributes.
    features=[c for c in df.columns if c.startswith("Curricular units 1st sem")]+["Previous qualification (grade)","Admission grade"]
    if len(features)!=8:raise ValueError(f"Unexpected academic columns: {features}")
    X=df[features];y=df.Target
    train_x,test_x,train_y,test_y=train_test_split(X,y,test_size=.2,stratify=y,random_state=42)
    fit_x,val_x,fit_y,val_y=train_test_split(train_x,train_y,test_size=.25,stratify=train_y,random_state=42)
    scores={}
    for name,estimator in candidates().items():
        model=pipeline(features,estimator).fit(fit_x,fit_y)
        scores[name]=float(f1_score(val_y,model.predict(val_x),average="macro"))
    winner=max(scores,key=scores.get)
    model=pipeline(features,candidates()[winner]).fit(train_x,train_y)
    pred=model.predict(test_x)
    base=DummyClassifier(strategy="most_frequent").fit(train_x,train_y).predict(test_x)
    result={"source":"UCI 697, Realinho et al., 2021, doi:10.24432/C5MC89, CC BY 4.0",
        "purpose":"external research benchmark only, different outcome; not a college accuracy estimate",
        "target":"Dropout / Enrolled / Graduate","records":len(df),"holdout_students":len(test_y),
        "model":winner,"validation_macro_f1":scores,
        "accuracy":float(accuracy_score(test_y,pred)),"balanced_accuracy":float(balanced_accuracy_score(test_y,pred)),
        "macro_f1":float(f1_score(test_y,pred,average="macro")),
        "dropout_recall":float(recall_score(test_y,pred,labels=["Dropout"],average="macro")),
        "majority_baseline_accuracy":float(accuracy_score(test_y,base)),
        "limitation":"random student holdout because public dataset has no cohort dates; no model artifact saved"}
    print("PUBLIC_BENCHMARK "+json.dumps(result,sort_keys=True))

if __name__=="__main__":main()
