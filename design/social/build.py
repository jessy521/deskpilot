"""Builds the profile banners and the YouTube thumbnail (macOS, needs Google Chrome and Pillow):

    cd mobile && flutter test --no-pub --update-goldens tool/store_screens_test.dart
    python3 design/social/build.py

linkedin.png 4200 x 700, x.png 1500 x 500, youtube.png 2560 x 1440, youtube-thumbnail.png 1280 x 720
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("video", HERE.parent / "video/build.py")
video = importlib.util.module_from_spec(spec)
spec.loader.exec_module(video)

LINE = "Control your computer <em>from your phone.</em>"
FACTS = "Free for Mac and Windows · lapwing.club"


def devices(left, top, zoom):
    """The laptop with the phone in front, 1000 x 660 before zoom."""
    return (f'<div style="position:absolute;left:{left}px;top:{top}px"><div style="position:relative;zoom:{zoom}">'
            + video.laptop(800, False, "left:70px;top:60px") + video.live_phone(300, "left:720px;top:0") + '</div></div>')


def words(left, top, width, size, small):
    return (f'<div style="position:absolute;left:{left}px;top:{top}px;width:{width}px"><h1 style="font-size:{size}px">{LINE}</h1>'
            f'<div style="font-size:{small}px;margin-top:{small}px">{FACTS}</div></div>')


def sun(left, top, size):
    return f'<div class="sun" style="left:{left}px;top:{top}px;width:{size}px;height:{size}px"></div>'


JOBS = [
    # Both sites put the round or square logo over the bottom left corner: the words start above or beside it.
    ("../social/linkedin.png", 4200, 700, sun(2720, -150, 1000) + words(1050, 150, 1500, 170, 56) + devices(2760, 50, .92)),
    ("../social/x.png", 1500, 500, sun(880, -70, 640) + words(70, 62, 780, 88, 27) + devices(860, 60, .58)),
    # Phones show only the middle 1235 x 338 of this; a TV shows all of it.
    ("../social/youtube.png", 2560, 1440, sun(1330, 420, 600) + words(680, 578, 690, 88, 28) + devices(1400, 566, .47)),
    ("../social/youtube-thumbnail.png", 1280, 720,
     f'<img src="{(video.store.WEB / "demo-poster.webp").as_uri()}" style="position:absolute;left:170px;top:0;width:1280px">'
     '<div style="position:absolute;inset:0;background:linear-gradient(90deg,#1e2230 26%,rgba(30,34,48,.82) 40%,transparent 62%)"></div>'
     '<h1 style="position:absolute;left:56px;top:150px;width:640px;color:#f5f1e8;font-size:138px;line-height:.98">Your laptop,<br>'
     '<em style="color:#f2b544">from your<br>phone.</em></h1>'),
]

if __name__ == "__main__":
    video.store.run(JOBS)
