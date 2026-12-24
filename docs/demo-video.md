# Demo video: script and shot list

One story, about 40 seconds: you're away from your desk, you ask your phone for something, you approve it, it's done.
Every step is something Lapwing does today. It should make sense with the sound off, so the captions carry it.

## Script

| Time | On screen | Caption | Voiceover |
|---|---|---|---|
| 0:00–0:04 | **A.** You on a sofa or in a café, phone in hand. No computer in sight. | The file you need is on your computer. | The file I need is on my computer. I'm not. |
| 0:04–0:08 | **B.** Phone: open Lapwing, tap *Work MacBook*. The live screen appears. | See it from your phone. | With Lapwing, I can see it from my phone. |
| 0:08–0:15 | **C.** Phone: tap the mic and speak. Your words appear in the box. Tap send. | Say what you need. | *(you, to the phone)* "Zip last month's invoices and put them on my desktop." |
| 0:15–0:20 | **D.** Phone: the steps tick through. Speed this part up. | It works on your computer. | It finds the files on my computer… |
| 0:20–0:26 | **E.** Phone, close up: the approval card. Hold for a second, then tap **Approve**. | It asks first. | …and asks before it changes anything. |
| 0:26–0:32 | **F.** The computer's own screen: the zip file appears on the desktop. | Done. | Done. |
| 0:32–0:37 | **G.** Phone: full screen, take control, open the zip with a tap. | Or take over yourself. | I can take over whenever I like. |
| 0:37–0:42 | **H.** End card: logo, *Control your computer from your phone*, lapwing.club | Mac and Windows · End-to-end encrypted | Lapwing. For Mac and Windows. |

**F is the shot that sells it.** Phone and computer in the same frame is the most convincing: the tap on Approve, then
the file appearing. If you can film only one thing with a camera, film that.

## Before you record

1. **Make sample invoices** on the Mac, so no real file shows. This makes four small PDFs dated last month:

   ```bash
   mkdir -p ~/Documents/Invoices && for d in 04 11 18 25; do echo "Sample invoice" | cupsfilter -i text/plain - > ~/Documents/Invoices/$(date -v1d -v-1m +%Y-%m)-$d.pdf 2>/dev/null; done
   ```

   If *Documents/Invoices* already exists, move your real files out of it first.
2. **Clean up the computer.** Clear the desktop, close other apps, use the Lapwing wallpaper
   (`design/store/wallpaper.svg`) or a plain colour, and rename the laptop *Work MacBook* in the phone app.
3. **Turn on Do Not Disturb** on both. Charge the phone. Hide the email address: don't open the ⋮ menu.
4. **Use the Android app** for the phone shots. Voice needs a Gemini or Groq key on the computer.
5. **Use your most capable model**, and run the request two or three times first. If it words things differently
   each time, that's fine; if it takes a wrong turn, start a new chat. Delete the zip between takes.

## Recording

- **Phone (B, C, D, E, G):** Android's screen recorder, from Quick Settings. Turn on *Show touches* and record the
  microphone. One take of the whole thing, then cut it up.
- **Computer (F):** press ⌘⇧5 and record the whole screen during that same take, so the two match.
- **Camera (A, and F if you can):** another phone, held sideways, by a window. Lock focus and exposure on the screen.
- **Voiceover:** record it afterwards in a quiet room. Leave your spoken request in C as it was.

Film more than you need: start 3 seconds early and stop 3 seconds late on every shot.

## Editing

- 1920 × 1080, 30 frames a second. Put phone recordings in a frame on the paper colour `#f5f1e8`.
- Captions: large, at most six words, on screen for at least two seconds.
- **You may speed up the waiting in D**, but put a small "sped up" in the corner. Don't fake a result or hide a retry:
  the first thing people do is try exactly this.
- Music: quiet, and licensed for this use (YouTube's Audio Library has free tracks). No songs from Spotify.
- Export a second version, 1080 × 1920, for Shorts, Reels and TikTok: shots B to F only, about 25 seconds.

## Where it goes

- **YouTube**, titled *Control your laptop from your phone with AI | Lapwing*, with lapwing.club on the first line of
  the description. Product Hunt and Google Play both take a YouTube link.
- The top of the Product Hunt gallery, and the guide page `/control-laptop-from-phone/`.

## Check before publishing

- [ ] No email address, real file name, notification or face you don't have permission to show
- [ ] It makes sense with the sound off
- [ ] The first three seconds show the problem, not a logo
- [ ] Play it on a phone: can you read the approval card?
