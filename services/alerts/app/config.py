import os

DATABASE_URL = os.environ["DATABASE_URL"]
BROKER_URL = os.environ["BROKER_URL"]
AUTO_RESOLVE_INTERVAL_S = int(os.environ.get("AUTO_RESOLVE_INTERVAL_S", "5"))
