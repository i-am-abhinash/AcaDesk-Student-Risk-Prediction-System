"""
AcaDesk Advanced Risk Intelligence Engine v3.0
==============================================
Unified intelligence for Student Risk Prediction.
Supports trend-based pattern recognition, SHAP explainability, 
and intervention impact simulation.

Guarantees:
  • Single Source of Truth: Used by Insight Center & Deep Analysis.
  • Pattern Recognition: Learns from historical trends.
  • Three-tier: Low / Medium / High.
  • Real Explainability: Positive Drivers (+) and Protective Factors (-).
"""

from __future__ import annotations
import math
import random
import threading
from typing import Any

# ═══════════════════════════════════════════════════════════════
#  SECTION 1 — COLUMN SYNONYM REGISTRY
# ═══════════════════════════════════════════════════════════════

FIELD_SYNONYMS: dict[str, list[str]] = {
    "attendance_pct":       ["attendance_pct", "avg_attendance", "att", "satt", "attendance"],
    "internal_marks":       ["internal_marks", "avg_marks", "marks", "smarks", "internal"],
    "mid_exam_score":       ["mid_exam_score", "mid_marks", "midterm_score", "mid_score"],
    "assignment_marks":     ["assignment_marks", "assignment_score", "assignments"],
    "lab_marks":            ["lab_marks", "lab_performance", "lab_score", "lab"],
    "backlog_count":        ["backlog_count", "backlogs", "backlog", "sbkl", "arrears"],
    "cgpa":                 ["cgpa", "cumulative_gpa", "gpa"],
    "semester_gpa":         ["semester_gpa", "sgpa", "sem_gpa"],
    "consecutive_absences": ["consecutive_absences", "consec_absences"],
    "leave_frequency":      ["leave_frequency", "leave_count", "leaves_taken"],
    "tenth_percentage":     ["tenth_percentage", "tenth_pct", "ssc_percentage"],
    "inter_percentage":     ["inter_percentage", "inter_pct", "intermediate_pct"],
    "entrance_score":       ["entrance_score", "eamcet_score", "jee_score"],
}

DOMAIN_LABELS: dict[str, str] = {
    "attendance":          "Attendance",
    "backlogs":            "Active Backlogs",
    "cgpa_marks":          "Academic Standing (CGPA)",
    "mid_exam":            "Mid-Exam Performance",
    "internal_marks":      "Internal Assessments",
    "academic_background": "Prior Academic Record",
    "assignments":         "Assignment Consistency",
    "lab":                 "Lab & Practical Performance",
    "cons_absences":       "Attendance Patterns",
    "leave_frequency":     "Leave Patterns",
    "trend":               "Academic Trend",
}

# ═══════════════════════════════════════════════════════════════
#  SECTION 2 — INTELLIGENT SCORERS
# ═══════════════════════════════════════════════════════════════

def _calculate_trend(history: list[float]) -> float:
    """Returns -1.0 (improving) to +1.0 (deteriorating). 0.0 is stable."""
    if len(history) < 2: return 0.0
    n = len(history)
    x = list(range(n))
    y = history
    x_mean = sum(x) / n
    y_mean = sum(y) / n
    num = sum((x[i] - x_mean) * (y[i] - y_mean) for i in range(n))
    den = sum((x[i] - x_mean)**2 for i in range(n))
    if den == 0: return 0.0
    slope = num / den
    # Slope of -5 marks/sem is significant deterioration
    return max(-1.0, min(1.0, -slope / 10.0))

class _RiskIntelligence:
    def __init__(self, features: dict[str, float | None], is_first_year: bool = False):
        self.f = features
        self.is_first_year = is_first_year
        self.compute()

    def compute(self):
        """Unvalidated advisory rules, only measured core features."""
        from logic.risk_features import number,RANGES
        mapping={
            "Attendance":("avg_attendance",35 if self.is_first_year else 25,75,40),
            "Internal Marks":("avg_marks",25 if self.is_first_year else 15,60,40),
            "Mid Exam":("mid_exam_score",15 if self.is_first_year else 10,60,40),
            "Attendance Change":("attendance_change",12,0,25),
            "Internal Marks Change":("internal_marks_change",10,0,30)}
        if self.is_first_year:
            mapping.update({"10th Grade":("tenth",10,60,40),"Prior Education":("prior_higher_education",10,60,40)})
        else:
            mapping.update({"CGPA":("cgpa",20,6.5,4),"SGPA":("sgpa",20,6.5,4),
                            "SGPA Change":("sgpa_change",12,0,3),"Pass Rate":("subject_pass_percentage",20,85,55)})
        contributions={};total=0
        for label,(key,weight,safe,span) in mapping.items():
            val=number(self.f.get(key),RANGES[key])
            if val is None:continue
            total+=weight
            contributions[label]=weight*max(0,min(1,(safe-val)/span))
        if not self.is_first_year:
            for label,key,weight,span in (("Backlogs","backlogs",30,4),("Backlog Growth","backlog_growth",15,3)):
                val=number(self.f.get(key),RANGES[key])
                if val is None:continue
                total+=weight
                contributions[label]=weight*max(0,min(1,val/span))
        self.risk_score=round(100*sum(contributions.values())/total) if total else 50
        self.level="High" if self.risk_score>=60 else ("Medium" if self.risk_score>=30 else "Low")
        self.contributions={k:round(100*v/total,1) for k,v in contributions.items() if total and v>0}

# ═══════════════════════════════════════════════════════════════
#  SECTION 3 — PUBLIC API
# ═══════════════════════════════════════════════════════════════

class AdvancedRiskPredictor:
    def __init__(self, db_handler=None, cache=None):
        self.db = db_handler
        self.cache = cache if cache is not None else getattr(db_handler,"cache",None)
        self._models = {}
        self._model_lock = threading.RLock()

    def _approved(self,cohort):
        from logic.model_registry import manifest,load_model
        directory=getattr(self.cache,"model_dir",None)
        meta=manifest(directory,cohort)
        version=meta["sha256"] if meta else None
        with self._model_lock:
            stored=self._models.get(cohort)
            if stored is None or stored[0]!=version:
                stored=(version,load_model(directory,cohort,meta) if meta else None)
                self._models[cohort]=stored
            return stored[1]

    @staticmethod
    def _cohort(row,year=None):
        from logic.academic_cache import year_key
        return "first_year" if year_key(year or row.get("year") or row.get("syear") or row.get("current_year") or "2")=="1" else "standard"

    def _version(self):
        from logic.model_registry import manifest
        directory=getattr(self.cache,"model_dir",None)
        from logic.portable_model import load_release
        portable=load_release()
        return ["academic-core-v2",portable[1] if portable else None]+[(manifest(directory,c) or {}).get("sha256") for c in ("first_year","standard")]

    def analyze(self, student_row: dict[str, Any], year: Any = None) -> dict[str, Any]:
        if self.cache is None:
            return self._analyze_uncached(student_row,year)
        return self.cache.cached_prediction("individual",[student_row],self._version(),str(year),lambda:self._analyze_uncached(student_row,year))

    def _analyze_uncached(self, student_row, year=None):
        from logic.risk_features import FIRST,STANDARD,derive,DERIVED
        features={}
        for logical,synonyms in FIELD_SYNONYMS.items():
            features[logical]=next((student_row[s] for s in synonyms if s in student_row and student_row[s] is not None),None)
        yr=str(year or student_row.get("year") or student_row.get("syear") or student_row.get("current_year") or "2")
        first=self._cohort(student_row,year)=="first_year"
        aliases={"avg_attendance":"attendance_pct","avg_marks":"internal_marks","backlogs":"backlog_count","sgpa":"semester_gpa",
                 "tenth":"tenth_percentage","inter":"inter_percentage"}
        normalized=dict(student_row)
        for k,v in aliases.items():
            if normalized.get(k) is None:normalized[k]=features.get(v)
        model_row=derive(normalized)
        # Derived history is supplied by the validated local snapshot, not inferred.
        if self.cache is not None and student_row.get("id") is not None and self.cache.get_student(student_row["id"])==student_row:
            for k in DERIVED:model_row[k]=student_row.get(k)
        approved_features=FIRST if first else STANDARD
        from logic.portable_model import load_release,predict
        portable=predict(student_row,load_release())
        approved=self._approved("first_year" if first else "standard")
        # Missing all core evidence is not a reliable prediction; flag for human review.
        if model_row["avg_attendance"] is None and model_row["avg_marks"] is None:
            approved=None
        if approved and not set(approved[1]["features"])<=set(approved_features):approved=None
        if approved:
            import pandas as pd
            model,meta=approved
            frame=pd.DataFrame([{k:model_row.get(k) for k in meta["features"]}],columns=meta["features"]).astype(float)
            probs={str(k):float(v) for k,v in zip(model.classes_,model.predict_proba(frame)[0])}
            level=max(probs,key=probs.get)
            score=round(100*(probs["High"]+0.5*probs["Medium"]))
            confidence_score=round(100*probs[level])
            confidence=f"{confidence_score}% model estimate (not calibrated)"
            explanation=f"Forecast of next-semester failed subjects: {level}. Class probabilities are model estimates, not guaranteed outcomes."
            source="historical_outcome_model"
            drivers={};protective={}
        elif portable:
            score,level=portable["score"],portable["level"]
            confidence=portable["confidence"]
            confidence_score=None
            explanation=portable["explanation"]
            source=portable["source"]
            drivers={};protective={}
        else:
            # Explicitly label an untrained advisory heuristic. No invented model accuracy.
            intel=_RiskIntelligence(model_row,first)
            score=int(intel.risk_score)
            level=intel.level
            if model_row["avg_attendance"] is None and model_row["avg_marks"] is None:
                score,level=50,"Medium"
            confidence="Not validated"
            confidence_score=None
            explanation="Provisional rule-based screening only; no accepted historical-outcome model or insufficient current inputs. Requires faculty review."
            source="unvalidated_heuristic"
            drivers={k:v for k,v in intel.contributions.items() if v>0}
            protective={k:v for k,v in intel.contributions.items() if v<0}
        return {"score":score,"risk_score":score,"level":level,"risk_category":level,"confidence":confidence,
                "confidence_score":confidence_score,"source":source,"drivers":drivers,"protective":protective,
                "explanation":explanation,"recommendations":[{"action":"Faculty review and supportive follow-up","reason":"Review actual academic evidence; do not use prediction as an automatic decision."}],
                "trends":{},"student_info":{"name":student_row.get("display_name",student_row.get("name","Unknown")),
                "reg_no":student_row.get("display_reg_no",student_row.get("registration_no","N/A")),
                "dept":student_row.get("branch_name",student_row.get("dept","General")),"year":yr,"is_first_year":first},
                "contributions":dict(drivers,**protective),"status_badge":"AT RISK" if level=="High" else ("WATCHLIST" if level=="Medium" else "GOOD")}

    def simulate_intervention(self, student_row: dict[str, Any], interventions: list[dict]) -> dict:
        """
        Interventions: list of { "factor": "backlog_count", "change": -2 }
        """
        mock_row = student_row.copy()
        for action in interventions:
            factor = action["factor"]
            change = action["change"]
            if factor in mock_row:
                mock_row[factor] = max(0, mock_row[factor] + change)
            elif factor == "attendance_pct":
                mock_row["attendance_pct"] = min(100, mock_row.get("attendance_pct", 75) + change)
        
        new_report = self.analyze(mock_row)
        return {
            "new_score": new_report["score"],
            "new_level": new_report["level"],
            "reduction": 0 # to be calc by caller or added here
        }

    def _generate_reasoning(self, level, score, drivers, protective, f) -> str:
        if level == "Low":
            text = f"This student is currently classified as Low Risk ({score}/100). "
            if protective:
                text += f"Academic stability is primarily driven by {', '.join(list(protective.keys())[:2])}. "
            text += "Periodic monitoring is recommended to maintain this trajectory."
        elif level == "Medium":
            text = f"This student is at Medium Risk. "
            if drivers:
                text += f"The primary concerns are {', '.join(list(drivers.keys())[:2])}. "
            if protective:
                text += f"However, {', '.join(list(protective.keys())[:1])} provides a significant buffer, preventing a High Risk classification. "
            text += "Early mentoring is advised."
        else:
            text = f"This student is classified as High Risk ({score}/100). "
            if drivers:
                text += f"Strong evidence of deterioration is seen in {', '.join(list(drivers.keys())[:3])}. "
            text += "Immediate faculty intervention and parent communication are required."
        return text

    def _generate_recommendations(self, drivers, f) -> list[dict]:
        recs = []
        if "Backlogs" in drivers:
            recs.append({"action": "Academic Counselling", "reason": "High impact from active backlogs detected."})
        if "Attendance" in drivers:
            recs.append({"action": "Attendance Intervention", "reason": "Attendance pattern is falling below safety thresholds."})
        if "Internal Marks" in drivers:
            recs.append({"action": "Faculty Mentoring", "reason": "Deteriorating internal assessment scores."})
        if not recs:
            recs.append({"action": "General Monitoring", "reason": "Maintain current academic engagement."})
        return recs

    def batch_analyze(self,students):
        if self.cache is None:return self._batch_uncached(students)
        result=self.cache.cached_prediction("batch",students,self._version(),None,lambda:self._batch_uncached(students))
        return tuple(result)

    def _batch_uncached(self,students):
        # Same prediction path for the dashboard and individual analysis.
        global_stats={"High":0,"Medium":0,"Low":0};branch_stats={}
        for row in students:
            report=self.analyze(row)
            level=report["level"];branch=str(row.get("branch","Unknown"))
            global_stats[level]+=1
            branch_stats.setdefault(branch,{"High":0,"Medium":0,"Low":0})[level]+=1
        return global_stats,branch_stats

    def get_model_evaluation_metrics(self):
        from logic.model_registry import reports
        return reports(getattr(self.cache,"model_dir",None))
