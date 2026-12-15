"""Versioned, shared academic feature contract.

Trends are changes between two actual consecutive finalized semesters, never
inferred from a low GPA or synthesized. Units must already be normalized.
"""
import math

VERSION="academic-core-v2"
FIRST=("avg_attendance","avg_marks","mid_exam_score","tenth","prior_higher_education","attendance_change","internal_marks_change")
STANDARD=("avg_attendance","cgpa","sgpa","backlogs","avg_marks","mid_exam_score",
          "sgpa_change","attendance_change","internal_marks_change","subject_pass_percentage","backlog_growth")
MODEL_FEATURES=tuple(dict.fromkeys(FIRST+STANDARD))
EXCLUDED=frozenset(("assignment_marks","lab_performance","leave_frequency","consecutive_absences"))
RAW_EXTRA=("sgpa","term_units_enrolled","term_units_passed","term_finalized")
DERIVED=("prior_higher_education","attendance_change","internal_marks_change","sgpa_change","subject_pass_percentage","backlog_growth")
RANGES={k:(0,100) for k in ("avg_attendance","avg_marks","mid_exam_score","tenth","inter","diploma","prior_higher_education","subject_pass_percentage")}
RANGES.update(cgpa=(0,10),sgpa=(0,10),backlogs=(0,365),sgpa_change=(-10,10),attendance_change=(-100,100),internal_marks_change=(-100,100),backlog_growth=(-365,365))

def number(v,bounds=None):
    try:x=float(v)
    except (TypeError,ValueError,OverflowError):return None
    if not math.isfinite(x) or (bounds and not bounds[0]<=x<=bounds[1]):return None
    return x

def finalized(row):
    return str(row.get("term_finalized","")).strip().lower() in {"1","1.0","true","yes","finalized","completed","closed","published"}

def semester(v):
    n=number(v,(1,30))
    return int(n) if n is not None and n.is_integer() else None

def derive(row,history=()):
    values={k:number(row.get(k),RANGES[k]) for k in MODEL_FEATURES if k not in DERIVED}
    # The two alternative qualifications are not interchangeable when both exist.
    prior=[number(row.get(k),RANGES[k]) for k in ("inter","diploma")]
    prior=[p for p in prior if p is not None]
    values["prior_higher_education"]=prior[0] if len(prior)==1 else None
    values.update({k:None for k in DERIVED if k!="prior_higher_education"})
    if not finalized(row):return values
    from logic.portable_model import ratio
    fraction=ratio(row.get("term_units_enrolled"),row.get("term_units_passed"))
    values["subject_pass_percentage"]=100*fraction if fraction is not None else None
    current=semester(row.get("semester"))
    if current is None:return values
    current_records=[h for h in history if semester(h.get("semester"))==current]
    prior_records=[h for h in history if semester(h.get("semester"))==current-1]
    if len(current_records)>1 or len(prior_records)!=1 or not finalized(prior_records[0]):return values
    previous=prior_records[0]
    for output,key in (("attendance_change","avg_attendance"),("internal_marks_change","avg_marks"),("sgpa_change","sgpa"),("backlog_growth","backlogs")):
        a=number(row.get(key),RANGES[key]);b=number(previous.get(key),RANGES[key])
        if a is not None and b is not None:values[output]=a-b
    return values
