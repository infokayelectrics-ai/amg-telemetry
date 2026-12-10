#!/usr/bin/env python3
"""Build a DaVinci Resolve project from the timeline evo_cut.py writes.

    python resolve_project.py A45_Night_Run_4K.fcpxml [--render] [--log-lut X.cube]

With Resolve's scripting API (Studio, or free with external scripting allowed
in Preferences > System > General) it: creates project "NIGHT SIGNAL A45",
sets 3840x2160 24p, imports the timeline (original clips on V1 at the cut
points, engine audio under, one audio track per stem), puts the Forest LUT on
shots 01-06 and the Cold Night LUT on 07-14, and queues an H.265 4K render
(--render starts it). Resolve must be running.

Without the API it prints the steps to do the same by hand in the free version.
"""
import argparse, os, platform, re, shutil, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LUTS = HERE.parent / "media" / "luts"
NAME = "NIGHT SIGNAL A45"


def resolve_paths():
    s = platform.system()
    if s == "Windows":
        pd = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Blackmagic Design" / "DaVinci Resolve"
        return (pd / "Support" / "Developer" / "Scripting" / "Modules",
                Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"), pd / "Support" / "LUT")
    if s == "Darwin":
        base = Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve")
        return (base / "Developer" / "Scripting" / "Modules",
                Path("/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"),
                base / "LUT")
    return (Path("/opt/resolve/Developer/Scripting/Modules"), Path("/opt/resolve/libs/Fusion/fusionscript.so"),
            Path("/opt/resolve/LUT"))


def connect():
    mods, lib, _ = resolve_paths()
    os.environ.setdefault("RESOLVE_SCRIPT_API", str(mods.parent))
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", str(lib))
    sys.path.append(str(mods))
    try:
        import DaVinciResolveScript as dvr  # noqa: N813
        return dvr.scriptapp("Resolve")
    except Exception as e:  # module missing or the library refused to load
        print(f"Resolve scripting not available: {e}")
        return None


def install_luts(extra):
    """Copy the LUTs into Resolve's LUT folder (may need admin rights); return their paths."""
    _, _, lut_dir = resolve_paths()
    dst = lut_dir / "AMG"
    out = {}
    for src in [LUTS / "AMG_Forest_Golden.cube", LUTS / "AMG_Cold_Night.cube"] + ([Path(extra)] if extra else []):
        try:
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / src.name)
            out[src.stem] = str(dst / src.name)
        except OSError:
            out[src.stem] = str(src)        # absolute path also works for SetLUT
    return out


def manual(fcpxml, out_dir):
    print(f"""
Do this in DaVinci Resolve (free):
 1. Project Manager > New Project "{NAME}". File > Project Settings > Master Settings:
    Timeline resolution 3840x2160, Timeline frame rate 24, Playback frame rate 24. Save.
 2. File > Import > Timeline... > {fcpxml}
    Tick "Automatically import source clips into media pool". If clips show offline,
    right-click them in the Media Pool > Relink, and point at the A45_ordered folder.
 3. Timeline > Output Blanking > 2.39.
 4. Color page: copy {LUTS} *.cube into Resolve's LUT folder (Project Settings > Color
    Management > Open LUT Folder), Update Lists. Select shots 01-06 > right-click >
    LUTs > AMG > AMG_Forest_Golden; shots 07-14 > AMG_Cold_Night. If the clips are
    Mi-LOG, put the Log-to-709 LUT on node 1 and the look LUT on node 2.
    Add Film Grain (Effects) on a timeline node, size fine, strength low.
 5. Fairlight: the stems are on A2.. (A1 is the clip/engine audio at -18 dB). Check the
    loudness meter (Integrated) reads about -14 LUFS; nudge the stem bus fader if not.
 6. Deliver: Format MP4, Codec H.265, Resolution 3840x2160, Frame rate 24,
    Quality: Restrict to 40000 Kb/s (or Automatic: Best), Encoder: your GPU if listed
    (NVIDIA/AMD/Intel/Apple); Audio AAC 320 kb/s. Location: {out_dir}. Add to Render
    Queue > Render All. If H.265 isn't offered in the free version on your machine,
    use H.264 at 60000 Kb/s.""")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fcpxml")
    ap.add_argument("--render", action="store_true", help="start the render, not only queue it")
    ap.add_argument("--log-lut", help="Mi-LOG to Rec.709 LUT, if the clips were shot in Log")
    a = ap.parse_args()
    fcpxml = Path(a.fcpxml).resolve()
    out_dir = fcpxml.parent
    resolve = connect()
    if not resolve:
        print("Usual reason: the free version of Resolve only runs scripts from inside the app "
              "(Workspace > Scripts), not from outside; or Resolve isn't running.")
        manual(fcpxml, out_dir)
        return
    pm = resolve.GetProjectManager()
    proj = pm.CreateProject(NAME) or pm.CreateProject(f"{NAME} {len(pm.GetProjectListInCurrentFolder())}")
    if not proj:
        sys.exit("Could not create the project.")
    for k, v in (("timelineResolutionWidth", "3840"), ("timelineResolutionHeight", "2160"),
                 ("timelineFrameRate", "24"), ("timelinePlaybackFrameRate", "24")):
        proj.SetSetting(k, v)
    luts = install_luts(a.log_lut)
    proj.RefreshLUTList()
    tl = proj.GetMediaPool().ImportTimelineFromFile(str(fcpxml), {"timelineName": fcpxml.stem,
                                                                  "importSourceClips": True})
    if not tl:
        print("Timeline import failed through the API.")
        manual(fcpxml, out_dir)
        return
    proj.SetCurrentTimeline(tl)
    n_lut = 0
    for item in tl.GetItemListInTrack("video", 1) or []:
        m = re.match(r"(\d\d)_", item.GetName())
        shot = int(m.group(1)) if m else 99
        look = luts["AMG_Forest_Golden"] if shot <= 6 else luts["AMG_Cold_Night"]
        n_lut += bool(item.SetLUT(1, look))
    print(f"LUT set on {n_lut} clips (forest 01-06, cold night 07-14).")
    codecs = proj.GetRenderCodecs("mp4") or {}
    codec = next((v for k, v in codecs.items() if "265" in k or "HEVC" in k.upper()), None)
    if not codec:
        codec = next((v for k, v in codecs.items() if "264" in k), "H264")
        print("H.265 not offered by this Resolve: using H.264.")
    proj.SetCurrentRenderFormatAndCodec("mp4", codec)
    proj.SetRenderSettings({"SelectAllFrames": True, "TargetDir": str(out_dir),
                            "CustomName": f"{fcpxml.stem}_Resolve", "FormatWidth": 3840,
                            "FormatHeight": 2160, "FrameRate": 24.0, "ExportAudio": True})
    job = proj.AddRenderJob()
    pm.SaveProject()
    print(f"Project '{proj.GetName()}' saved, render job {job} queued ({codec}, 3840x2160 24p).")
    print("By hand: Timeline > Output Blanking > 2.39; check the Fairlight loudness meter (about -14 LUFS);"
          " add film grain; grade shot by shot.")
    if a.render:
        proj.StartRendering(job)
        print("Rendering started.")


if __name__ == "__main__":
    main()
