"""Upload secrets to Google Secret Manager without printing or copying them by hand.

Usage (from the project root, after `gcloud auth login` and `gcloud config set project ...`):

    python scripts/upload_secrets.py --env GROQ_API_KEY GEMINI_API_KEY TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID ^
        --file google-token=token.json --generate telegram-webhook-secret

--env NAME ...        read NAME from .env and store it as secret `name` (lowercase, dashes)
--file secret=path    store the contents of a file (e.g. your Google token) as `secret`
--generate secret     create a random 64-hex-character secret (for the Telegram webhook)

Re-running adds a new version of an existing secret. Values are never printed.
"""
import argparse
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

GCLOUD = shutil.which("gcloud")


def read_env(path: Path) -> dict:
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def run(args, data: bytes | None = None):
    return subprocess.run([GCLOUD, *args], input=data, capture_output=True)


def secret_exists(name: str) -> bool:
    return run(["secrets", "describe", name]).returncode == 0


def put_secret(name: str, value: bytes) -> bool:
    if secret_exists(name):
        result = run(["secrets", "versions", "add", name, "--data-file=-"], value)
    else:
        result = run(
            ["secrets", "create", name, "--data-file=-", "--replication-policy=automatic"],
            value,
        )
    if result.returncode != 0:
        print(f"  FAILED {name}: {result.stderr.decode(errors='replace').strip()[:300]}")
        return False
    print(f"  ok     {name}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", nargs="*", default=[])
    parser.add_argument("--file", nargs="*", default=[])
    parser.add_argument("--generate", nargs="*", default=[])
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()

    if not GCLOUD:
        print("gcloud not found. Install the Google Cloud CLI and open a NEW terminal.")
        return 1

    env = read_env(Path(args.env_file))
    failures = 0

    for key in args.env:
        value = env.get(key)
        if not value:
            print(f"  missing {key} in {args.env_file} (skipped)")
            failures += 1
            continue
        name = key.lower().replace("_", "-")
        failures += not put_secret(name, value.encode("utf-8"))

    for item in args.file:
        name, _, path = item.partition("=")
        file = Path(path)
        if not name or not file.exists():
            print(f"  missing file for {item!r} (skipped)")
            failures += 1
            continue
        failures += not put_secret(name, file.read_bytes())

    for name in args.generate:
        failures += not put_secret(name, secrets.token_hex(32).encode("ascii"))

    print("done" if not failures else f"done with {failures} problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
