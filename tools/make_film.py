#!/usr/bin/env python3
"""One-step night film: installs what is missing, then renders preview and 4K.

    python make_film.py            # clips + 'hurricane' track from ~/Downloads

Installs librosa/numpy with pip, and ffmpeg with winget (Windows) or brew (macOS)
if it is not on PATH. Writes A45_preview.mp4 (HD) and A45_Night_Run_4K.mp4 to
Downloads, each with a .cuts.txt cut list. Extra arguments go to evo_cut.py,
e.g. --log-lut "C:/LUTs/Mi-LOG_to_709.cube" if the clips were shot in Log.
"""
import os, platform, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DL = Path.home() / "Downloads"


def sh(cmd):
    print(">", " ".join(map(str, cmd)), flush=True)
    return subprocess.call(cmd)


def ensure_python_packages():
    try:
        import librosa, numpy  # noqa: F401
    except ImportError:
        if sh([sys.executable, "-m", "pip", "install", "--user", "librosa", "numpy"]):
            sys.exit("pip install librosa numpy failed.")


def ensure_ffmpeg():
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    system = platform.system()
    if system == "Windows":
        sh(["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-source-agreements",
            "--accept-package-agreements"])
        # winget adds ffmpeg to PATH for new terminals only: find it for this run.
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        for exe in base.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"):
            os.environ["PATH"] = str(exe.parent) + os.pathsep + os.environ["PATH"]
            break
    elif system == "Darwin":
        sh(["brew", "install", "ffmpeg"])
    else:
        sh(["sudo", "apt-get", "install", "-y", "ffmpeg"])
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg could not be installed automatically. Install it, then run this again.")


def main():
    ensure_python_packages()
    ensure_ffmpeg()
    extra = sys.argv[1:]
    cut = [sys.executable, str(HERE / "evo_cut.py"), "--clips", str(DL), "--max-length", "90"]
    for name, flags in (("A45_preview.mp4", ["--hd"]), ("A45_Night_Run_4K.mp4", [])):
        if sh(cut + flags + ["--out", str(DL / name)] + extra):
            sys.exit(f"Render of {name} failed; see the message above.")
    print(f"\nDone. Open in DaVinci Resolve:\n  {DL / 'A45_Night_Run_4K.mp4'}\n"
          f"  cut list: {DL / 'A45_Night_Run_4K.cuts.txt'}")


if __name__ == "__main__":
    main()
