import os

DATABASE_URL = os.environ["DATABASE_URL"]
BROKER_URL = os.environ["BROKER_URL"]
RULES_FILE = os.environ.get("RULES_FILE", "rules.yaml")
MAX_BATCH_SIZE = int(os.environ.get("MAX_BATCH_SIZE", "1000"))
