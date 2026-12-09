#!/usr/bin/env python3
"""Evo-style auto rough cut.

Takes your clips and your music track, finds the beats, cuts the clips on
them (slow on quiet parts, fast on loud parts), applies the Cold Night grade,
adds fine grain and 2.39:1 bars, and lays the track under it.

Needs: Python 3.9+, ffmpeg on PATH, and `pip install librosa numpy`.

Typical use (Windows, macOS or Linux):
    python evo_cut.py                        # clips + track from ~/Downloads
    python evo_cut.py --clips "D:/A45 shoot" --track "D:/music/hurricane.mp3"
    python evo_cut.py --log-lut "C:/LUTs/Mi-LOG_to_709.cube"   # if you shot Log
"""
import argparse, os, shutil, subprocess, sys, tempfile, json
from pathlib import Path

VIDEO = {".mp4", ".mov", ".mkv", ".m4v", ".avi"}
AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".aif", ".aiff"}
HERE = Path(__file__).resolve().parent
DEFAULT_LUT = HERE.parent / "media" / "luts" / "AMG_Cold_Night.cube"


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        sys.exit(f"ffmpeg failed:\n{' '.join(map(str, cmd))}\n{r.stderr[-1500:]}")
    return r.stdout


def duration(p):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(p)])
    return float(json.loads(out)["format"]["duration"])


def find_track(folder, given):
    if given:
        return Path(given)
    files = [p for p in Path(folder).iterdir() if p.suffix.lower() in AUDIO]
    hits = [p for p in files if "hurricane" in p.name.lower()]
    pick = (hits or sorted(files, key=lambda p: p.stat().st_mtime, reverse=True) or [None])[0]
    if not pick:
        sys.exit(f"No music file found in {folder}. Use --track.")
    return pick


def find_clips(folder, out_name):
    clips = sorted(p for p in Path(folder).iterdir()
                   if p.suffix.lower() in VIDEO and not p.name.startswith(out_name))
    if not clips:
        sys.exit(f"No video clips found in {folder}. Use --clips.")
    return clips


def plan_cuts(track, max_len):
    import numpy as np, librosa
    y, sr = librosa.load(str(track), sr=22050, mono=True)
    if max_len:
        y = y[: int(max_len * sr)]
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
    tempo = float(np.atleast_1d(tempo)[0])
    beats = list(beats)
    if len(beats) < 8:
        sys.exit("Could not find a beat in the track.")
    rms = librosa.feature.rms(y=y)[0]
    t_rms = librosa.times_like(rms, sr=sr)
    bars = beats[::4]
    energy = [float(rms[(t_rms >= a) & (t_rms < b)].mean()) for a, b in zip(bars, bars[1:])]
    lo, hi = np.quantile(energy, [0.35, 0.75])
    cuts, i = [], 0
    while i < len(bars) - 1:
        e = energy[i]
        if e < lo:            # quiet: intro / breakdown -> 2 bars a shot
            step_beats = 8
        elif e < hi:          # build -> 1 bar a shot
            step_beats = 4
        else:                 # drop -> half a bar a shot
            step_beats = 2
        b0 = i * 4
        b1 = min(b0 + step_beats, len(beats) - 1)
        if b1 <= b0:
            break
        cuts.append((beats[b0], beats[b1]))
        i = b1 // 4 if step_beats >= 4 else i + (1 if (b0 + step_beats) % 4 == 0 else 0)
        if step_beats == 2:   # second half of the bar
            b2 = min(b1 + 2, len(beats) - 1)
            if b2 > b1:
                cuts.append((beats[b1], beats[b2]))
            i += 1
    return tempo, cuts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    dl = Path.home() / "Downloads"
    ap.add_argument("--clips", default=str(dl), help="folder with your clips (default: Downloads)")
    ap.add_argument("--track", help="music file (default: a file with 'hurricane' in its name in the clips folder)")
    ap.add_argument("--out", default="A45_Night_Run_roughcut.mp4")
    ap.add_argument("--lut", default=str(DEFAULT_LUT), help="look LUT (default: AMG_Cold_Night.cube)")
    ap.add_argument("--log-lut", help="Log-to-Rec.709 LUT, if the clips were shot in Log")
    ap.add_argument("--hd", action="store_true", help="1920x1080 instead of 3840x2160 (faster)")
    ap.add_argument("--max-length", type=float, default=0, help="stop after this many seconds of the track")
    ap.add_argument("--grain", type=int, default=5, help="film grain strength, 0 for none")
    a = ap.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found. Install ffmpeg and add it to PATH.")
    track = find_track(a.clips, a.track)
    clips = find_clips(a.clips, Path(a.out).stem)
    print(f"Track: {track.name}\nClips: {len(clips)}")
    tempo, cuts = plan_cuts(track, a.max_length)
    print(f"Tempo ~{tempo:.0f} BPM, {len(cuts)} cuts, {cuts[-1][1]:.1f}s")

    W, H = (1920, 1080) if a.hd else (3840, 2160)
    bar = round((H - W / 2.39) / 2)
    work = Path(tempfile.mkdtemp(prefix="evo_cut_"))
    shutil.copy(a.lut, work / "look.cube")           # relative names avoid Windows path escaping
    chain = []
    if a.log_lut:
        shutil.copy(a.log_lut, work / "log.cube")
        chain.append("lut3d=log.cube")
    chain += [f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}", "fps=24",
              "lut3d=look.cube"]
    if a.grain:
        chain.append(f"noise=alls={a.grain}:allf=t")
    chain += [f"drawbox=0:0:iw:{bar}:black:fill", f"drawbox=0:ih-{bar}:iw:{bar}:black:fill", "format=yuv420p"]
    vf = ",".join(chain)

    lengths = {c: duration(c) for c in clips}
    cursor = {c: min(1.0, lengths[c] * 0.1) for c in clips}
    parts, log = [], []
    for n, (t0, t1) in enumerate(cuts):
        need = t1 - t0
        for k in range(len(clips)):
            c = clips[(n + k) % len(clips)]
            if cursor[c] + need > lengths[c]:
                cursor[c] = min(1.0, lengths[c] * 0.1)          # wrap round to the start of the take
            if cursor[c] + need <= lengths[c]:
                break
        else:
            sys.exit(f"Every clip is shorter than {need:.1f}s.")
        start = cursor[c]
        cursor[c] += need + 0.5
        part = work / f"p{n:04d}.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(c), "-t", f"{need:.3f}",
             "-an", "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", "15", part.name], cwd=work)
        parts.append(part.name)
        log.append(f"{n + 1:03d}  {t0:7.2f}s  {need:5.2f}s  {c.name}  from {start:.2f}s")
        print(f"\r{n + 1}/{len(cuts)}", end="", flush=True)
    print()
    (work / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    total = cuts[-1][1] - cuts[0][0]
    out = Path(a.out).resolve()
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-ss", f"{cuts[0][0]:.3f}", "-t", f"{total:.3f}", "-i", str(track),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
         "-af", f"afade=t=in:d=0.5,afade=t=out:st={max(0, total - 2.5):.3f}:d=2.5",
         "-shortest", "-movflags", "+faststart", str(out)], cwd=work)
    out.with_suffix(".cuts.txt").write_text("\n".join(log) + "\n")
    shutil.rmtree(work, ignore_errors=True)
    print(f"Done: {out}\nCut list: {out.with_suffix('.cuts.txt')}")


if __name__ == "__main__":
    main()
