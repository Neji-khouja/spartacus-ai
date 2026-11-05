import os
import yaml

# config.yaml lives in the project root, one level above core/
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f) or {}

MODEL = CONFIG["model"]
FALLBACK_MODEL = CONFIG["fallback_model"]
