"""One-time setup helpers for the cloud copy of Spartacus. Nothing secret is ever printed.

  python scripts/cloud_setup.py status
  python scripts/cloud_setup.py webhook https://YOUR-SERVICE.run.app     Telegram now talks to the cloud copy
  python scripts/cloud_setup.py scheduler https://YOUR-SERVICE.run.app   a job that checks due reminders every minute
  python scripts/cloud_setup.py unhook                                   Telegram goes back to your PC (polling)

Reads TELEGRAM_BOT_TOKEN from .env, and the webhook secret from Google Secret Manager.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

PROJECT_REGION = "europe-west1"
JOB = "spartacus-tick"
GCLOUD = shutil.which("gcloud")


def bot_token() -> str:
    env = Path(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                return line.partition("=")[2].strip().strip('"').strip("'")
    sys.exit("TELEGRAM_BOT_TOKEN not found in .env (run this from the project folder).")


def gcloud(*args, check=True):
    if not GCLOUD:
        sys.exit("gcloud not found: open a new terminal.")
    result = subprocess.run([GCLOUD, *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        sys.exit(f"gcloud failed: {result.stderr.strip()[:400]}")
    return result


def webhook_secret() -> str:
    return gcloud("secrets", "versions", "access", "latest", "--secret=telegram-webhook-secret").stdout.strip()


def telegram(method: str, **payload) -> dict:
    r = httpx.post(f"https://api.telegram.org/bot{bot_token()}/{method}", json=payload, timeout=20)
    return r.json()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    url = sys.argv[2].rstrip("/") if len(sys.argv) > 2 else ""

    if cmd == "status":
        info = telegram("getWebhookInfo").get("result", {})
        print("webhook url:     ", info.get("url") or "(none: Telegram is polled by your PC)")
        print("pending messages:", info.get("pending_update_count"))
        print("last error:      ", info.get("last_error_message") or "none")

    elif cmd == "webhook":
        if not url.startswith("https://"):
            sys.exit("Give the Service URL, starting with https://")
        out = telegram("setWebhook", url=f"{url}/telegram", secret_token=webhook_secret(),
                       allowed_updates=["message"])
        print("setWebhook:", out.get("description", out))

    elif cmd == "unhook":
        out = telegram("deleteWebhook")
        print("deleteWebhook:", out.get("description", out))

    elif cmd == "scheduler":
        if not url.startswith("https://"):
            sys.exit("Give the Service URL, starting with https://")
        gcloud("services", "enable", "cloudscheduler.googleapis.com")
        args = ["--location=" + PROJECT_REGION, "--schedule=* * * * *", f"--uri={url}/tick",
                "--http-method=POST", f"--headers=X-Tick-Token={webhook_secret()}",
                "--time-zone=Africa/Tunis", "--attempt-deadline=60s"]
        made = gcloud("scheduler", "jobs", "create", "http", JOB, *args, check=False)
        if made.returncode != 0 and "ALREADY_EXISTS" in made.stderr:
            made = gcloud("scheduler", "jobs", "update", "http", JOB, *args, check=False)
        if made.returncode != 0:
            sys.exit(f"scheduler failed: {made.stderr.strip()[:400]}")
        print(f"scheduler job '{JOB}' is set: it calls /tick every minute.")

    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
