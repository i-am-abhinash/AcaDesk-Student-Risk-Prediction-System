"""Load only institution-local, accepted future-outcome models."""
import hashlib
import json
import re
from pathlib import Path

def institution_model_directory(config,college):
    from logic.snapshot_store import cache_directory,scope_digest
    scope=scope_digest(config,college,"institution-model","Admin",None)
    return cache_directory().parent/"models"/scope

def manifest(directory,cohort):
    if not directory:return None
    try:
        obj=json.loads((Path(directory)/f"{cohort}.json").read_text(encoding="utf-8"))
        from logic.risk_features import FIRST,STANDARD,VERSION
        if obj.get("feature_contract")!=VERSION or obj.get("format")!=2 or obj.get("passed") is not True or obj.get("cohort")!=cohort or obj.get("target")!="next_semester_failed_subjects":
            return None
        if not re.fullmatch("[0-9a-f]{64}",obj.get("sha256","")):
            return None
        allowed=FIRST if cohort=="first_year" else STANDARD
        if not obj.get("features") or not set(obj["features"])<=set(allowed):return None
        return obj
    except (OSError,ValueError,TypeError):
        return None

def load_model(directory,cohort,meta=None):
    import io,joblib
    meta=meta or manifest(directory,cohort)
    if not meta:return None
    try:
        blob=(Path(directory)/f"{cohort}-{meta['sha256']}.pkl").read_bytes()
        if hashlib.sha256(blob).hexdigest()!=meta["sha256"]:return None
        model=joblib.load(io.BytesIO(blob))
        if set(model.classes_)!={"Low","Medium","High"}:return None
        return model,meta
    except Exception:
        return None

def reports(directory):
    return {cohort:meta for cohort in ("first_year","standard") if (meta:=manifest(directory,cohort)) is not None}
