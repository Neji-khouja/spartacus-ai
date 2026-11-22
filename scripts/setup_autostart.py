"""Start Spartacus automatically at Windows login, with no window.
Run once from the project root, inside the spartacus env:
    python scripts/setup_autostart.py            install (also creates spartacus.bat for start/stop commands)
    python scripts/setup_autostart.py --remove   stop it and uninstall
    python scripts/setup_autostart.py --run-now  install and start it now
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK = "Spartacus"
LAUNCHER = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Spartacus.vbs"

def main():
    if sys.platform != "win32":
        sys.exit("This script is for Windows.")
    sys.path.insert(0, str(ROOT / "scripts"))
    from run_agent import python_exes
    py, pyw = python_exes()
    ctl = ROOT / "scripts" / "spartacus_ctl.py"
    bat = ROOT / "spartacus.bat"
    if "--remove" in sys.argv:
        subprocess.run([py, str(ctl), "stop"])
        LAUNCHER.unlink(missing_ok=True)
        subprocess.run(["schtasks", "/delete", "/tn", TASK, "/f"], capture_output=True)   # an older install
        bat.unlink(missing_ok=True)
        (ROOT / "run_spartacus.bat").unlink(missing_ok=True)
        print("Autostart removed.")
        return
    bat.write_text(f'@echo off\r\n"{py}" "{ctl}" %*\r\n', encoding="ascii", errors="replace")
    (ROOT / "run_spartacus.bat").unlink(missing_ok=True)          # the old launcher
    run = f'"{pyw}" "{ROOT / "scripts" / "run_agent.py"}"'
    # a script in the user's Startup folder runs at login without administrator rights
    # (a scheduled task with an on-logon trigger needs them); window style 0 = no window
    LAUNCHER.parent.mkdir(parents=True, exist_ok=True)
    LAUNCHER.write_text(f'CreateObject("WScript.Shell").Run "{run.replace(chr(34), chr(34) * 2)}", 0, False\r\n',
                        encoding="ascii", errors="replace")
    print("Installed: Spartacus starts at login, with no window.")
    print(f"Control it with:  spartacus start | stop | restart | status | logs   (from {ROOT})")
    if "--run-now" in sys.argv:
        subprocess.run([py, str(ctl), "start"])

if __name__ == "__main__":
    main()