"""Legacy entry point. Synthetic training has been removed."""
from scripts.train_real_models import main
if __name__=="__main__":
    raise SystemExit(main())
