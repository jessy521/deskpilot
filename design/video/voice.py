"""Puts a voiceover and music.wav on both silent videos and writes lapwing-final.mp4 and
lapwing-final-tall.mp4 (needs ffmpeg):

    python3 design/video/voice.py recording.wav
    python3 design/video/voice.py recording.wav 0-4.14 4.47-7.2 ...    # or say where each line is, in seconds

The recording holds the eight lines of README.md in order, with a pause of a second or more between them. Shorter
pauses inside a line are kept. If the number of lines found isn't eight, it says what it found and stops.
"""
import pathlib
import re
import subprocess
import sys

import assemble

HERE = pathlib.Path(__file__).resolve().parent
SCENES = [seconds for _, seconds in assemble.SCENES]
LEAD = 0.35  # the line starts just after its scene has faded in


def lines(path, pause, quiet=-38):
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", f"silencedetect=n={quiet}dB:d={pause}", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", log).groups()
    total = int(h) * 3600 + int(m) * 60 + float(s)
    starts = [max(0, float(x)) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    ends += [total] * (len(starts) - len(ends))
    edges = [0, *[x for pair in zip(starts, ends) for x in pair], total]
    return [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a > 0.15]


def main(path, *cuts):
    found = [tuple(map(float, c.split("-"))) for c in cuts]
    for pause in () if cuts else (1.5, 1.2, 1.0, 0.8, 0.7, 0.6, 0.5):  # the longest pause that gives eight lines
        found = lines(path, pause)
        if len(found) >= len(SCENES):
            break
    for a, b in found:
        print(f"  {a:6.2f} to {b:6.2f}  {b - a:.2f} s")
    if len(found) != len(SCENES):
        sys.exit(f"Found {len(found)} lines, expected {len(SCENES)}.")
    chain, at = [], 0
    for i, ((a, b), room) in enumerate(zip(found, SCENES)):
        a, b = max(0, a - 0.05), b + 0.1
        need, have = b - a, room - LEAD - 0.1
        speed = max(1, need / have)
        if speed > 1.12:
            sys.exit(f"Line {i + 1} takes {need:.1f} s, but its scene has {have:.1f} s. Lengthen the scene in assemble.py.")
        if speed > 1:
            print(f"  line {i + 1} sped up {speed:.2f}x to fit")
        chain.append(f"[1:a]atrim={a}:{b},asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st={need - 0.06}:d=0.06,"
                     f"atempo={speed},adelay={round((at + LEAD) * 1000)}:all=1[v{i}]")
        at += room
    chain.append("".join(f"[v{i}]" for i in range(len(SCENES))) + f"amix={len(SCENES)}:normalize=0,highpass=f=70,"
                 f"loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{at},asplit[voice][key]")
    # the music sits well under the voice and dips further while someone speaks
    chain.append("[2:a]loudnorm=I=-27:TP=-6:LRA=11,aresample=48000[bed];"
                 "[bed][key]sidechaincompress=threshold=0.03:ratio=3:attack=60:release=600[low];"
                 "[voice][low]amix=2:normalize=0,alimiter=limit=0.84:level=0[a]")
    for silent, out in (("lapwing-demo", "lapwing-final"), ("lapwing-demo-tall", "lapwing-final-tall")):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", HERE / f"{silent}.mp4", "-i", path, "-i", HERE / "music.wav",
                        "-filter_complex", ";".join(chain), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", "-ac", "2", "-movflags", "+faststart", HERE / f"{out}.mp4"], check=True)
        print(HERE / f"{out}.mp4")


main(*sys.argv[1:])
