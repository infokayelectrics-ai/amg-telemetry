#!/usr/bin/env python3
"""One-step night film: installs what is missing, then renders preview and 4K.

    python make_film.py            # clips + 'hurricane' track from ~/Downloads

Installs librosa/numpy with pip, and ffmpeg with winget (Windows) or brew (macOS)
if it is not on PATH. Writes A45_preview.mp4 (HD) and A45_Night_Run_4K.mp4 to
Downloads, each with a .cuts.txt cut list and a .fcpxml Resolve timeline, then
builds the Resolve project (resolve_project.py) and opens the preview.
Extra arguments go to evo_cut.py, e.g. --clips <A45_ordered> --track <mix>
--stems <stem folder> (beats from the drum stem), or
--log-lut "C:/LUTs/Mi-LOG_to_709.cube" if the clips were shot in Log.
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
    film = DL / "A45_Night_Run_4K.mp4"
    log_lut = extra[extra.index("--log-lut") + 1:extra.index("--log-lut") + 2] if "--log-lut" in extra else []
    sh([sys.executable, str(HERE / "resolve_project.py"), str(film.with_suffix(".fcpxml"))]
       + (["--log-lut"] + log_lut if log_lut else []))
    print(f"\nDone.\n  4K film:  {film}\n  cut list: {film.with_suffix('.cuts.txt')}\n"
          f"  Resolve timeline: {film.with_suffix('.fcpxml')}\n  preview:  {DL / 'A45_preview.mp4'}")
    open_file(DL / "A45_preview.mp4")


def open_file(p):
    try:
        if platform.system() == "Windows":
            os.startfile(p)  # noqa: S606
        else:
            subprocess.Popen(["open" if platform.system() == "Darwin" else "xdg-open", str(p)])
    except OSError:
        pass


if __name__ == "__main__":
    main()
