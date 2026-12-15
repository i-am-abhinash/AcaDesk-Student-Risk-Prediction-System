"""Authorized, read-only review scanner using institution-local accepted models.

The legacy automatic parent email path is intentionally disabled: prior-semester
features were incomplete and the previous model could have been synthetic.
"""
from getpass import getpass

def run_scanner():
    from logic.central_auth import CentralAuth
    from logic.academic_cache import AcademicCache
    from logic.model_registry import institution_model_directory
    from logic.risk_engine import AdvancedRiskPredictor
    data,_=CentralAuth().login(input("Administrator username: ").strip(),getpass("Administrator password: "))
    if not data or data["user"]["role"]!="Admin" or not data.get("erp_config"):
        raise SystemExit("Authorized administrator and saved ERP configuration required")
    cache=AcademicCache(data["erp_config"],"Admin")
    try:
        cache.model_dir=institution_model_directory(data["erp_config"],data["user"]["college_name"])
        cache.refresh()
        predictor=AdvancedRiskPredictor(cache=cache)
        verified=review=unvalidated=0
        for row in cache.get_all_students():
            report=predictor.analyze(row)
            if report["source"]!="historical_outcome_model":
                unvalidated+=1
                continue
            verified+=1
            if report["level"]=="High":review+=1
        print(f"Accepted-model predictions: {verified}; high-risk faculty review: {review}; unvalidated/skipped: {unvalidated}")
        print("No student or parent notifications sent. Review actual evidence in AcaDesk.")
    finally:
        cache.close()

if __name__=="__main__":run_scanner()
