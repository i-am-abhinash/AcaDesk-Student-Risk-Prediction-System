"""Run locally as an authorized AcaDesk administrator, never in public CI."""
import argparse
from getpass import getpass
import json
import sys
import pandas as pd

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv",help="Authorized pseudonymized historical training export")
    source.add_argument("--erp",action="store_true",help="Read reviewed historical records from institution ERP")
    p.add_argument("--period-end-column")
    p.add_argument("--failed-subjects-column")
    p.add_argument("--confirm-real-data",action="store_true",help="Confirm authorized actual outcomes and feature availability at observation time")
    p.add_argument("--cohort",choices=["both","first_year","standard"],default="both")
    args=p.parse_args(argv)
    if not args.confirm_real_data:
        p.error("Explicit confirmation of real, authorized, time-correct data is required.")
    if args.erp and not (args.period_end_column and args.failed_subjects_column):
        p.error("ERP mode requires the two reviewed column names.")
    from logic.central_auth import CentralAuth
    from logic.model_registry import institution_model_directory
    from logic.real_training import validate_records,train_cohort,publish
    login,message=CentralAuth().login(input("Administrator username: ").strip(),getpass("Administrator password: "))
    if not login or login["user"]["role"]!="Admin" or not login.get("erp_config"):
        raise SystemExit("Authorized administrator and saved ERP mapping required.")
    config=login["erp_config"]
    directory=institution_model_directory(config,login["user"]["college_name"])
    if args.csv:
        data=pd.read_csv(args.csv,dtype={"student_key":str})
    else:
        from logic.db_handler import DBHandler
        from logic.erp_training import read_pairs
        db=DBHandler(config)
        try:data=read_pairs(db,args.period_end_column,args.failed_subjects_column)
        finally:db.close()
    data=validate_records(data)
    failed=False
    for cohort in (["first_year","standard"] if args.cohort=="both" else [args.cohort]):
        try:
            model,report=train_cohort(data,cohort)
            report["source"]="authorized ERP historical outcomes" if args.erp else "administrator-attested historical CSV"
            published=publish(directory,cohort,model,report)
            print(json.dumps({"cohort":cohort,"published":published,"counts":report["counts"],"heldout":report["test"],"baseline":report["baseline"],"selected_model":report["model"]},indent=2))
            failed |= not published
        except ValueError as exc:
            print(str(exc),file=sys.stderr)
            failed=True
    return int(failed)

if __name__=="__main__":
    sys.exit(main())
