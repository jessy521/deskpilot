"""Joins 1-cafe.mp4 and the scene images into two silent videos (needs ffmpeg and Google Chrome):

    python3 design/video/assemble.py

lapwing-demo.mp4 is 1920 x 1080, lapwing-demo-tall.mp4 is 1080 x 1920. voice.py adds the voice and music.
"""
import pathlib
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FPS, FADE = 24, 0.4
# HD colours, said out loud: otherwise the images come out slightly green
BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
SCENES = [("1-cafe", 5.5), ("2-see", 4), ("3-ask", 5.5), ("4-working", 3.5), ("5-approve", 4), ("6-done", 3),
          ("7-take-over", 3.5), ("8-end", 6)]
CAPTION = """<!doctype html><meta charset="utf-8"><style>
@import url('https://fonts.googleapis.com/css2?family=Instrument+Serif&display=block');
body { margin: 0; width: 1920px; height: 1080px; overflow: hidden; }
div { position: absolute; inset: auto 0 0; height: 460px; background: linear-gradient(transparent, rgba(20,16,10,.78)); }
p { position: absolute; left: 110px; bottom: 74px; margin: 0; color: #fff; letter-spacing: -.02em;
    font: 104px/1 'Instrument Serif', serif; }
</style><div></div><p>The file you need is on your computer.</p>"""


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def scene(job):
    tmp, name, seconds, last, tall = job
    length = seconds + (0 if last else FADE)  # the fade into the next scene overlaps its start
    out = tmp / f"{name}.mp4"
    end = ["-t", length, "-r", FPS, "-an", "-c:v", "libx264", "-crf", 14, "-preset", "veryfast", "-pix_fmt", "yuv420p", *BT709, out]
    images = HERE / ("scenes/tall" if tall else "scenes")
    width, height = (1080, 1920) if tall else (1920, 1080)
    if name == "1-cafe" and tall:  # the caption sits above the clip, which is cropped to follow the person
        ffmpeg("-loop", 1, "-framerate", FPS, "-t", length, "-i", images / "1-cafe.png", "-i", HERE / "1-cafe.mp4", "-filter_complex",
               "[0:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[p];"
               "[1:v]crop=554:720:'330+75*min(t/4,1)':0,scale=1080:1404:flags=lanczos:out_color_matrix=bt709,"
               "tpad=stop_mode=clone:stop_duration=3,setsar=1[v];[p][v]overlay=0:516", *end)
        return
    if name == "1-cafe":  # hold the last frame; the caption leaves before the phone comes up
        ffmpeg("-i", HERE / "1-cafe.mp4", "-loop", 1, "-framerate", FPS, "-t", length, "-i", tmp / "caption.png", "-filter_complex",
               f"[0:v]scale=1920:1080:flags=lanczos:out_color_matrix=bt709,tpad=stop_mode=clone:stop_duration=3,setsar=1[v];"
               "[1:v]format=rgba,fade=in:st=0.3:d=0.4:alpha=1,fade=out:st=3.8:d=0.4:alpha=1[c];[v][c]overlay", *end)
        return
    frames = round(length * FPS)
    zoom = "1" if last else f"1+0.05*on/{frames}"
    # enlarged first: zoompan moves in whole pixels, which shows as a shake at normal size
    ffmpeg("-i", images / f"{name}.png", "-vf",
           f"scale={4 * width}:-1:flags=lanczos:out_color_matrix=bt709:out_range=tv,format=yuv444p,zoompan=z='{zoom}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2'"
           f":d={frames}:s={width}x{height}:fps={FPS},setsar=1", *end)


def main(tall):
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        (tmp / "c.html").write_text(CAPTION)
        subprocess.run([CHROME, "--headless", "--hide-scrollbars", f"--user-data-dir={tmp}/profile", "--window-size=1920,1080",
                        "--force-device-scale-factor=1", "--default-background-color=00000000", "--virtual-time-budget=8000",
                        f"--screenshot={tmp}/caption.png", (tmp / "c.html").as_uri()], check=True, capture_output=True, timeout=60)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(scene, [(tmp, n, s, n == SCENES[-1][0], tall) for n, s in SCENES]))
        inputs, chain, at, prev = [], [], 0, "0:v"
        for i, (name, seconds) in enumerate(SCENES):
            inputs += ["-i", tmp / f"{name}.mp4"]
            if i:
                chain.append(f"[{prev}][{i}:v]xfade=transition=fade:duration={FADE}:offset={at}[x{i}]")
                prev = f"x{i}"
            at += seconds
        ffmpeg(*inputs, "-f", "lavfi", "-t", at, "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", ";".join(chain),
               "-map", f"[{prev}]", "-map", f"{len(SCENES)}:a", "-t", at, "-c:v", "libx264", "-crf", 18, "-preset", "medium",
               "-pix_fmt", "yuv420p", *BT709, "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", HERE / ("lapwing-demo-tall.mp4" if tall else "lapwing-demo.mp4"))


if __name__ == "__main__":
    main(False)
    main(True)
