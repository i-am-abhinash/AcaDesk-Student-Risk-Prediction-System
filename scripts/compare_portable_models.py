"""Public-data model selection comparison; no independent third-site claims."""
import json
import numpy as np
import pandas as pd
from scripts.train_portable_model import UCI,OU,download,portugal,uk
from scripts.validate_portable_spain import candidates,fit,assess

def main():
    data=pd.concat([portugal(download(UCI,10_000_000)),uk(download(OU,100_000_000))],ignore_index=True)
    results=[]
    for name,factory in candidates().items():
        held=[]
        for site in sorted(data.institution.unique()):
            train=data[data.institution.ne(site)];test=data[data.institution.eq(site)]
            model=fit(factory,train)
            held.append((site,test.y,model.predict_proba(test[["x"]])[:,1],int(train.y.mode().iloc[0])))
        options=[]
        for threshold in np.arange(.20,.71,.025):
            folds=[dict(assess(y,p,float(threshold),base),held_out=site) for site,y,p,base in held]
            options.append({"model":name,"threshold":float(threshold),"folds":folds,"all_passed":all(f["passed"] for f in folds),
                            "worst_balanced_accuracy":min(f["balanced_accuracy"] for f in folds),"worst_recall":min(f["incomplete_recall"] for f in folds)})
        best=max(options,key=lambda x:(x["all_passed"],x["worst_balanced_accuracy"],x["worst_recall"]))
        results.append(best)
    winner=max(results,key=lambda x:(x["all_passed"],x["worst_balanced_accuracy"],x["worst_recall"]))
    result={"students":len(data),"results":results,"selected":winner["model"],"selected_threshold":winner["threshold"],
            "limitation":"Development model and threshold selection only; Spain remains external, no deployment approval."}
    print("MODEL_COMPARISON "+json.dumps(result,sort_keys=True,allow_nan=False),flush=True)
    with open("portable_comparison.json","w") as stream:json.dump(result,stream,indent=2,allow_nan=False)

if __name__=="__main__":main()
