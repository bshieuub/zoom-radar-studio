"""Build standalone Windows .exe distribution using PyInstaller."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)


def main():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("[SETUP] Installing pyinstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "ZoomRadarStudio",
        f"--add-data=index.html{sep}.",
        f"--add-data=assets{sep}assets",
        f"--add-data=.env.example{sep}.",
        f"--add-data=knowledge.example.json{sep}.",
        "server.py",
    ]
    print("[BUILD] Running:", " ".join(cmd))
    subprocess.check_call(cmd)
    print("\n[DONE] Ban dong goi nam tai: dist/ZoomRadarStudio/")
    print("       De phan phoi, nen ca thu muc dist/ZoomRadarStudio thanh file .zip gui hoc vien.")


if __name__ == "__main__":
    main()
