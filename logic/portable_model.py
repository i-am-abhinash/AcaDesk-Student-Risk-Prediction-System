"""Portable public-data progression model, distinct from institution-specific models.

Only finalized term/module enrollment and successful completion counts are inputs.
Never substitute cumulative backlogs, GPA, marks, or attendance for these counts.
The compact release format contains coefficients, not student data or pickle.
"""
import hashlib
import json
import math
from pathlib import Path

MODEL_PATH=Path(__file__).resolve().parents[1]/"models"/"portable_progression.json"
TARGET="any_registered_unit_not_passed_in_next_observed_period"
FEATURE="previous_registered_unit_completion_ratio"

def ratio(enrolled,passed):
    try:
        n,p=float(enrolled),float(passed)
    except (TypeError,ValueError,OverflowError):
        return None
    if not (math.isfinite(n) and math.isfinite(p) and n>0 and 0<=p<=n):
        return None
    return p/n

def row_ratio(row):
    if str(row.get("term_finalized","")).strip().lower() not in {"1","1.0","true","yes","finalized","completed","closed","published"}:
        return None
    return ratio(row.get("term_units_enrolled"),row.get("term_units_passed"))

def load_release(path=None):
    try:
        raw=Path(path or MODEL_PATH).read_bytes()
        obj=json.loads(raw)
        if obj.get("format")!=1 or obj.get("target")!=TARGET or obj.get("feature")!=FEATURE:
            return None
        if obj.get("model")!="balanced_logistic" or obj.get("passed") is not True:
            return None
        folds=obj.get("transfer_tests",[])
        sites={f["held_out"] for f in folds}
        if len(sites)<2 or len(sites)!=len(folds) or not all(f["passed"] is True for f in folds):
            return None
        if not all(math.isfinite(float(obj[k])) for k in ("intercept","coefficient")):
            return None
        return obj,hashlib.sha256(raw).hexdigest()
    except (OSError,ValueError,TypeError,KeyError):
        return None

def predict(row,release=None):
    x=row_ratio(row)
    if x is None or release is None:
        return None
    meta,digest=release
    z=float(meta["intercept"])+float(meta["coefficient"])*x
    p=1/(1+math.exp(-max(-700,min(700,z))))
    score=round(100*p)
    # Screening bands are a policy, not three observed outcome classes.
    level="High" if p>=0.65 else ("Medium" if p>=0.35 else "Low")
    return {"score":score,"level":level,"source":"portable_progression_model","confidence":"Uncalibrated cross-institution estimate",
            "explanation":"Public-data model of an incomplete next observed enrollment period, conditional on another enrollment. Screening bands are provisional; transfer to this college has not been verified.",
            "target":TARGET,"model_digest":digest}
