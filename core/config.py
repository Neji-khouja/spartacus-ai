import os
import yaml

# config.yaml lives in the project root, one level above core/
with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.yaml"), encoding="utf-8") as f:
    CONFIG = yaml.safe_load(f) or {}

MODEL = CONFIG["model"]
FALLBACK_MODEL = CONFIG["fallback_model"]
