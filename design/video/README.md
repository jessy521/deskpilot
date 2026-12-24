# Lapwing demo video: Google Vids kit

About 40 seconds, landscape 16:9. Scene 1 is an AI clip you generate from the prompt below. Scenes 2 to 8 are the
finished images in `scenes/`.

**Don't run scenes 2 to 8 through "Animate".** AI video redraws the picture, so the words on the app's screen would
come out garbled and the app would show things it doesn't do. Give them movement with a slow zoom in Vids instead.

## The finished videos (35 seconds)

- `lapwing-final.mp4`: 1920 x 1080, for YouTube, Product Hunt and the website
- `lapwing-final-tall.mp4`: 1080 x 1920, for Shorts, Reels and TikTok

Both have captions, the AI Studio voice (`voice.wav`) and a quiet track of our own (`music.wav`, made by `music.py`;
replace the file to use another). `lapwing-demo.mp4` and `lapwing-demo-tall.mp4` are the same without sound. To rebuild:

```bash
python3 design/video/build.py && python3 design/video/music.py && python3 design/video/assemble.py
```

```bash
python3 design/video/voice.py design/video/voice.wav 0-4.14 4.47-7.2 7.67-12.26 12.85-14.6 15.19-17.16 17.8-18.14 18.7-20.41 20.92-25.55
```

The rest of this page is the kit for making it by hand in Google Vids. `assemble.py` has the final scene lengths.

## Scenes

| # | File | Seconds | Voiceover (paste one line per scene) |
|---|---|---|---|
| 1 | *AI clip, prompt below* | 5 | The file I need is on my computer. I'm not. |
| 2 | `scenes/2-see.png` | 5 | With Lapwing, I can see it from my phone. |
| 3 | `scenes/3-ask.png` | 6 | I just say it: zip last month's invoices, and put them on my desktop. |
| 4 | `scenes/4-working.png` | 4 | It finds the files on my computer. |
| 5 | `scenes/5-approve.png` | 5 | And it asks before making changes. |
| 6 | `scenes/6-done.png` | 5 | Done. |
| 7 | `scenes/7-take-over.png` | 4 | I can take over whenever I like. |
| 8 | `scenes/8-end.png` | 6 | Lapwing. Control your computer from your phone. Free, for Mac and Windows. |

Voice: calm, warm, conversational, not an advert. Captions are already in the images; scene 1 needs one added in Vids:
**The file you need is on your computer.**

## Steps in Google Vids

Use Chrome, Firefox or Edge on a computer; Vids can't edit in Safari.

1. Start a blank landscape video with eight scenes. Put one image from `scenes/` in each of scenes 2 to 8, filling
   the frame, and set the seconds from the table.
2. Scene 1: open **Create AI videos**, paste the prompt below, choose Landscape and 5 seconds, then **Generate** and
   **Insert**.
3. On each scene: **Voiceover**, **Current scene**, enter that scene's line, **Insert voiceover**, and pick a voice.
   Use the same voice throughout.
4. Add the caption to scene 1, the zooms and the music, then export as an MP4.

A personal Google account gets 60 seconds of AI clips and 50 credits a month (a voiceover costs 1), so there is room
for several tries at scene 1. A work account may get more, or have it switched off by its admin.
(Google's help pages, read 24 December 2026.)

## Prompt for scene 1 (AI clip, landscape)

```text
A person in their thirties sits at a small table by the window of a quiet café in warm morning light. They pat the empty
space beside them as if looking for a laptop, realise they left it at home, then smile slightly and pick up their phone.
The back of the phone faces the camera, so its screen is never visible. Medium shot, slow gentle push-in, shallow depth
of field, natural colours with cream and amber tones, realistic documentary style. Soft café ambience, no speech, no
music. No text, no logos, no laptop in the shot.
```

If the person looks odd, use this one, which shows no face:

```text
Close-up over the shoulder of a person on a train, their hands resting on an empty fold-down table beside a paper coffee
cup. They reach into a jacket pocket and take out a phone, holding it with the screen turned away from the camera. Fields
pass by outside the window in soft golden light. Slow, steady camera, shallow depth of field, cream and amber tones,
realistic. Quiet train ambience, no speech, no music. No text, no logos, no laptop in the shot.
```

## Prompt for the whole storyboard (optional)

For "Help me create" (File, then Storyboard, in a new blank video). It writes its own draft, so you will still have to
swap in the images above and correct the script. Building the eight scenes by hand is usually quicker.

```text
Create a 40-second landscape product demo for Lapwing, a free app that lets you see and control your Mac or Windows
computer from your phone, with an AI assistant built in. Audience: people who often need a file or a task done on a
computer they are away from. Tone: calm, warm, plain. Use exactly 8 short scenes: 1) someone is away from their computer
and needs a file on it; 2) they see the computer's screen on their phone; 3) they ask for last month's invoices to be
zipped; 4) the assistant finds the files; 5) it asks for approval before making the change; 6) the zip file appears on
the desktop; 7) they can take control themselves; 8) end card: "Control your computer from your phone", lapwing.club.
One short voiceover sentence per scene. Do not invent features, prices, numbers, reviews or customer names.
```

## Look and sound

- Paper `#f5f1e8`, ink `#1e2230`, amber `#f2b544`, dark amber `#b97c17`. Headings: Instrument Serif. Text: Geist.
- Same slow zoom (about 105%) on scenes 2 to 7, a simple cross-fade between them, no zoom on the end card.
- Music: one quiet acoustic or soft electronic track from Vids' own library, low under the voice.

## Before you publish

- [ ] The images show sample data and a drawn laptop, not a recording. Don't call the video a real recording.
- [ ] The Play Store page wants real footage of the app in its preview video, so film the shots in `docs/demo-video.md`
      for that one, or replace scenes 3 to 6 with a screen recording.
- [ ] Google's help page says generated clips are "for use only within Vids" and doesn't say whether that covers an
      exported video posted in public. Check Google's terms, or film scene 1 yourself: it's a five-second shot.
- [ ] Watch it once with the sound off and once on a phone.

To rebuild the images: see `design/video/build.py`.
