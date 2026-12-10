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
    python evo_cut.py --stems "D:/music/hurricane_stems"         # beats from the drum stem

With --stems, beats come from the drum stem (cleaner onsets) and the cut uses
--track, or the sum of the stems if no --track is given. The music is set to
--music-lufs (default -14 LUFS). Next to the film and its .cuts.txt it writes
a .fcpxml timeline (original, ungraded clips + one audio track per stem) that
DaVinci Resolve, free version included, imports with File > Import > Timeline.
"""
import argparse, os, re, shutil, subprocess, sys, tempfile, json
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import quoteattr

VIDEO = {".mp4", ".mov", ".mkv", ".m4v", ".avi"}
AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".aif", ".aiff"}
HERE = Path(__file__).resolve().parent
DEFAULT_LUT = HERE.parent / "media" / "luts" / "AMG_Cold_Night.cube"
DAY_LUT = HERE.parent / "media" / "luts" / "AMG_Forest_Golden.cube"


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        sys.exit(f"ffmpeg failed:\n{' '.join(map(str, cmd))}\n{r.stderr[-1500:]}")
    return r.stdout


def duration(p):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(p)])
    return float(json.loads(out)["format"]["duration"])


def media_info(p):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,r_frame_rate",
               "-of", "json", str(p)])
    j = json.loads(out)
    kinds = [s["codec_type"] for s in j.get("streams", [])]
    return {"duration": float(j["format"]["duration"]), "video": "video" in kinds, "audio": "audio" in kinds}


def find_stems(spec):
    """--stems: a folder, or a list of files. Returns (stems, drum_stem)."""
    files = []
    for s in spec or []:
        q = Path(s)
        files += sorted(f for f in q.iterdir() if f.suffix.lower() in AUDIO) if q.is_dir() else [q]
    files = [f.resolve() for f in files if f.exists()]
    drum = next((f for f in files if re.search(r"drum|percus|beat", f.name, re.I)), None)
    return files, drum


def loudness(path, start=0.0, length=0.0):
    """Integrated loudness in LUFS (EBU R128) of a stretch of an audio file."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-i", str(path)]
    if length:
        cmd += ["-t", f"{length:.3f}"]
    r = subprocess.run(cmd + ["-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else None


def find_track(folder, given):
    if given:
        return Path(given).resolve()
    files = [p for p in Path(folder).iterdir() if p.suffix.lower() in AUDIO]
    hits = [p for p in files if "hurricane" in p.name.lower()]
    pick = (hits or sorted(files, key=lambda p: p.stat().st_mtime, reverse=True) or [None])[0]
    if not pick:
        sys.exit(f"No music file found in {folder}. Use --track.")
    return pick.resolve()


def find_clips(folder, out_name):
    clips = sorted(p.resolve() for p in Path(folder).iterdir()
                   if p.suffix.lower() in VIDEO and not p.name.startswith(out_name)
                   and not p.with_suffix(".cuts.txt").exists())   # skip earlier renders
    if not clips:
        sys.exit(f"No video clips found in {folder}. Use --clips.")
    return clips


def plan_cuts(track, max_len, beat_track=None):
    import numpy as np, librosa
    y, sr = librosa.load(str(track), sr=22050, mono=True)
    if max_len:
        y = y[: int(max_len * sr)]
    end = len(y) / sr
    yb = y
    if beat_track:                      # drum stem: same timeline, cleaner onsets
        yb, _ = librosa.load(str(beat_track), sr=22050, mono=True)
        yb = yb[: len(y)]
    hop = 512
    oenv = librosa.onset.onset_strength(y=yb, sr=sr, hop_length=hop)
    tempo, bf = librosa.beat.beat_track(onset_envelope=oenv, sr=sr, hop_length=hop, trim=False)
    tempo = float(np.atleast_1d(tempo)[0])
    # The tracker keeps ticking through breaks (no drums) at its own tempo.
    # Keep only beats on a real onset; the gaps get evenly spaced beats below.
    bf = np.asarray(bf, dtype=int)
    if len(bf):
        st = oenv[bf]
        bf = bf[st > 0.25 * np.median(st[st > 0])] if (st > 0).any() else bf[:0]
    beats = list(librosa.frames_to_time(bf, sr=sr, hop_length=hop))
    if len(beats) < 8:
        sys.exit("Could not find a beat in the track.")
    # Least-squares spacing: librosa rounds beats to its 23ms hop, which makes
    # the median gap 2-3% off and the filled-in intro drift off the beat.
    # Index each beat by its place on the grid, so gaps don't throw the fit off.
    med = float(np.median(np.diff(beats)))
    idx = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(np.diff(beats) / med)))])
    period = float(np.polyfit(idx, beats, 1)[0])
    tempo = 60.0 / period
    filled = [beats[0]]
    for b in beats[1:]:                       # fill breaks: even steps between real beats
        n = max(1, round((b - filled[-1]) / period))
        step = (b - filled[-1]) / n
        filled += [filled[-1] + step * k for k in range(1, n)] + [b]
    beats = filled
    while beats[0] - period > 0.05:          # fill a quiet intro the tracker skipped
        beats.insert(0, beats[0] - period)
    while beats[-1] + period < end - 0.05:   # and a quiet outro
        beats.append(beats[-1] + period)
    rms = librosa.feature.rms(y=y)[0]
    t_rms = librosa.times_like(rms, sr=sr)

    def bar_energy(t):
        m = (t_rms >= t) & (t_rms < t + 4 * period)
        return float(rms[m].mean()) if m.any() else 0.0

    energies = [bar_energy(t) for t in beats[::4]]
    lo, hi = np.quantile(energies, [0.35, 0.75])
    cuts, i = [], 0
    while i < len(beats) - 1:
        e = bar_energy(beats[i])
        step = 8 if e < lo else 4 if e < hi else 2   # quiet: 2 bars, build: 1 bar, drop: half a bar
        j = min(i + step, len(beats) - 1)
        cuts.append((beats[i], beats[j]))
        i = j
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
    ap.add_argument("--day-lut", default=str(DAY_LUT),
                    help="LUT for the day shots (default AMG_Forest_Golden.cube); 'none' to use --lut everywhere")
    ap.add_argument("--day-shots", default="1-6", help="clip number prefixes that get --day-lut (default 1-6)")
    ap.add_argument("--stems", nargs="+", help="stem folder or files; the drum stem drives the beat")
    ap.add_argument("--beat-track", help="audio to detect beats on (default: the drum stem, else --track)")
    ap.add_argument("--music-lufs", type=float, default=-14.0, help="music loudness (default -14 LUFS)")
    ap.add_argument("--engine-db", type=float, default=-18.0,
                    help="clip (engine) audio level in the Resolve timeline, dB (default -18)")
    a = ap.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found. Install ffmpeg and add it to PATH.")
    work = Path(tempfile.mkdtemp(prefix="evo_cut_"))
    stems, drum = find_stems(a.stems)
    if a.track or not stems:
        track = find_track(a.clips, a.track)
    else:                               # no full mix given: sum the stems
        track = work / "stem_mix.wav"
        ins = sum((["-i", str(f)] for f in stems), [])
        run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex",
             f"amix=inputs={len(stems)}:normalize=0:duration=longest", str(track)])
    beat_track = Path(a.beat_track).resolve() if a.beat_track else drum
    clips = find_clips(a.clips, Path(a.out).stem)
    print(f"Track: {track.name}\nStems: {len(stems)}\nBeats from: {(beat_track or track).name}\nClips: {len(clips)}")
    tempo, cuts = plan_cuts(track, a.max_length, beat_track)
    print(f"Tempo ~{tempo:.0f} BPM, {len(cuts)} cuts, {cuts[-1][1]:.1f}s")

    W, H = (1920, 1080) if a.hd else (3840, 2160)
    bar = round((H - W / 2.39) / 2)
    shutil.copy(a.lut, work / "look.cube")           # relative names avoid Windows path escaping
    day = a.day_lut and a.day_lut.lower() != "none"
    if day:
        shutil.copy(a.day_lut, work / "day.cube")
    lo_s, _, hi_s = a.day_shots.partition("-")
    day_range = range(int(lo_s), int(hi_s or lo_s) + 1)

    def vf_for(clip):
        m = re.match(r"(\d+)_", clip.name)
        look = "day.cube" if day and m and int(m.group(1)) in day_range else "look.cube"
        chain = []
        if a.log_lut:
            chain.append("lut3d=log.cube")
        chain += [f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}", "fps=24",
                  f"lut3d={look}"]
        if a.grain:
            chain.append(f"noise=alls={a.grain}:allf=t")
        chain += [f"drawbox=0:0:iw:{bar}:black:fill", f"drawbox=0:ih-{bar}:iw:{bar}:black:fill", "format=yuv420p"]
        return ",".join(chain)

    if a.log_lut:
        shutil.copy(a.log_lut, work / "log.cube")

    lengths = {c: duration(c) for c in clips}
    cursor = {c: min(1.0, lengths[c] * 0.1) for c in clips}
    parts, log, edl = [], [], []
    # Snap every cut to the 24fps frame grid and size each part in whole frames,
    # so rounding can't build up and push later cuts off the beat.
    frames = [(round(t0 * 24), round(t1 * 24)) for t0, t1 in cuts]
    for n, (t0, t1) in enumerate(cuts):
        nf = frames[n][1] - frames[n][0]
        need = nf / 24
        for k in range(len(clips)):
            c = clips[(n + k) % len(clips)]
            if cursor[c] + need + 0.1 > lengths[c]:
                cursor[c] = min(1.0, lengths[c] * 0.1)          # wrap round to the start of the take
            if cursor[c] + need + 0.1 <= lengths[c]:
                break
        else:
            sys.exit(f"Every clip is shorter than {need:.1f}s.")
        start = cursor[c]
        cursor[c] += need + 0.5
        part = work / f"p{n:04d}.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(c), "-t", f"{need + 0.5:.3f}",
             "-an", "-vf", vf_for(c), "-frames:v", str(nf), "-c:v", "libx264", "-preset", "fast", "-crf", "15", part.name], cwd=work)
        parts.append(part.name)
        log.append(f"{n + 1:03d}  {t0:7.2f}s  {need:5.2f}s  {c.name}  from {start:.2f}s")
        edl.append((c, start, frames[n][0] - frames[0][0], nf))
        print(f"\r{n + 1}/{len(cuts)}", end="", flush=True)
    print()
    (work / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    total = (frames[-1][1] - frames[0][0]) / 24
    t_in = frames[0][0] / 24
    lufs = loudness(track, t_in, total)
    gain = (a.music_lufs - lufs) if lufs is not None else 0.0
    print(f"Music: {lufs if lufs is not None else float('nan'):.1f} LUFS, gain {gain:+.1f} dB")
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-ss", f"{t_in:.3f}", "-t", f"{total:.3f}", "-i", str(track),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
         "-af", f"volume={gain:.2f}dB,alimiter=limit=0.89:level=false,"
                f"afade=t=in:d=0.5,afade=t=out:st={max(0, total - 2.5):.3f}:d=2.5",
         "-shortest", "-movflags", "+faststart", str(out)], cwd=work)
    got = loudness(out)
    log.append(f"music {lufs if lufs is not None else float('nan'):.1f} LUFS -> {a.music_lufs:.0f} LUFS "
               f"(gain {gain:+.1f} dB, film measures {got if got is not None else float('nan'):.1f} LUFS), track from {t_in:.2f}s, tempo {tempo:.1f} BPM")
    out.with_suffix(".cuts.txt").write_text("\n".join(log) + "\n")
    write_fcpxml(out.with_suffix(".fcpxml"), out.stem, edl, stems or [track], t_in,
                 frames[-1][1] - frames[0][0], gain, a.engine_db)
    shutil.rmtree(work, ignore_errors=True)
    print(f"Done: {out}\nCut list: {out.with_suffix('.cuts.txt')}\nResolve timeline: {out.with_suffix('.fcpxml')}")


def write_fcpxml(path, name, edl, music, t_in, nframes, music_gain, engine_db):
    """FCPXML 1.9 timeline: the original clips on V1 at the cut points (ungraded,
    so you grade in Resolve), engine audio under at engine_db, and each stem
    (or the mix) on its own audio lane, gained to the target loudness."""
    def rt(sec):                                   # rational time on a 1/24000 grid
        f = Fraction(round(sec * 24000), 24000)
        return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"

    def fr(n):
        return f"{n}/24s" if n % 24 else f"{n // 24}s"

    assets, ids = [], {}
    for p in [c for c, *_ in edl] + list(music):
        if p in ids:
            continue
        info = media_info(p)
        ids[p] = f"r{len(ids) + 2}"
        assets.append(f'    <asset id="{ids[p]}" name={quoteattr(p.stem)} start="0s" duration="{rt(info["duration"])}" '
                      f'hasVideo="{int(info["video"])}" hasAudio="{int(info["audio"])}" format="r1" '
                      f'audioSources="1" audioChannels="2">\n'
                      f'      <media-rep kind="original-media" src={quoteattr(p.as_uri())}/>\n    </asset>')
    spine = []
    for k, (c, start, at, nf) in enumerate(edl):
        conn = ""
        if k == 0:                                 # music lanes hang off the first clip
            conn = "".join(
                f'\n        <asset-clip ref="{ids[m]}" lane="-{i + 1}" name={quoteattr(m.stem)} '
                f'offset="{rt(start)}" start="{rt(t_in)}" duration="{fr(nframes)}" audioRole="music">'
                f'<adjust-volume amount="{music_gain:+.1f}dB"/></asset-clip>'
                for i, m in enumerate(music))
        spine.append(f'      <asset-clip ref="{ids[c]}" name={quoteattr(c.stem)} offset="{fr(at)}" '
                     f'start="{rt(start)}" duration="{fr(nf)}" tcFormat="NDF">'
                     f'<adjust-volume amount="{engine_db:+.1f}dB"/>{conn}</asset-clip>')
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.9">
  <resources>
    <format id="r1" name="FFVideoFormat2160p24" frameDuration="1/24s" width="3840" height="2160"/>
{chr(10).join(assets)}
  </resources>
  <library>
    <event name={quoteattr(name)}>
      <project name={quoteattr(name)}>
        <sequence format="r1" duration="{fr(nframes)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
          <spine>
{chr(10).join(spine)}
          </spine>
        </sequence>
      </project>
    </event>
  </library>
</fcpxml>
''')


if __name__ == "__main__":
    main()
