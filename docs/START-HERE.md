<!-- markdownlint-disable MD033 -->

# 🟢 Start Here — the friendly version

**New here? Not a programmer? This page is for you.**

Much of this project is written for tinkerers and reverse-engineers, and it *looks*
intimidating — pages about kernels, serial consoles, and disk partitions. You don't
need any of that to get value out of this.

This page answers four questions, in plain language, in about five minutes.
Every section ends with a link to the deep stuff — follow it **only if you want to**.

---

## The short version: three things to install

| What | Where it runs | Get it |
|---|---|---|
| **HAP Manager** — copies your music onto the HAP, adds the missing album covers, rebuilds your Spotify lists, repairs the library, starts the phone remote | Windows and Mac | [Windows](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAPManager.exe) · [Mac](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAP-Manager-macOS.zip) |
| **HAP Revival for iPhone** — the remote in your pocket: now playing, your whole library, playlists, covers | iPhone | [App Store](https://apps.apple.com/app/id6841986729) · *in review, coming soon* |
| **HAP Revival for Android** — the same remote | Android phones | [Google Play](https://play.google.com/store/apps/details?id=us.poulpe.haprevival) · *in review, coming soon* |

That is all most people need. HAP Manager updates itself; if you used HAP Sync or HAP List, it
has already replaced them. Everything else in this repository is for tinkerers.

---

## 1. What is this machine?

The Sony **HAP-Z1ES** (and its smaller sibling, the **HAP-S1**) is a music player
with a hard drive inside and a very, very good sound chip. You put your music files
on it, and it plays them beautifully into your hi-fi.

```text
   Your music             The Sony HAP                Your amp / headphones
  (FLAC, DSD…)      ┌──────────────────────────┐
  ───────────►      │  hard drive  +  hi-fi     │      ───────────►   🔊
   over Wi-Fi       │  sound chip ("the DAC")   │                  (the good sound)
                    └──────────────────────────┘
```

That's it. Music goes in, gorgeous sound comes out. The hardware is from 2014 and
still sounds better than most things you can buy new today.

---

## 2. What's the problem this project fixes?

Sony stopped updating the software in January 2021 and walked away. The machine
still sounds wonderful — but the software around it got stuck in time:

- copying music onto it is needlessly painful,
- no Tidal, no Qobuz, no Roon, no AirPlay,
- the phone remote app hasn't been touched in years and may disappear.

**HAP-Revival fixes the software — without ever touching the sound.** The part that
makes it sound amazing stays exactly as Sony built it. We only rebuild the bits
Sony abandoned.

---

## 3. What can I do *today*?

Four things, all safe, no soldering, no risk to your device:

```text
  🎵  Copy my music onto it          📱  Control it like a phone app
  ┌────────────────────────┐        ┌────────────────────────┐
  │  HAP Manager — one app  │        │  play / pause / info    │
  │  Windows or Mac         │        │  cover art, settings    │
  │  finds the HAP for you  │        │  add to home screen 📲  │
  └────────────────────────┘        └────────────────────────┘

  📻  Internet radio, back           🔎  Browse your library
  ┌────────────────────────┐        ┌────────────────────────┐
  │  Sony hid it — it was   │        │  artists, albums,       │
  │  never actually gone.   │        │  tracks, tap to play.   │
  │  Thousands of stations. │        │  In the same remote.    │
  └────────────────────────┘        └────────────────────────┘
```

- **🎵 HAP Manager** — one program for Windows and Mac (formerly HAP Sync and HAP List). It
  finds the HAP, copies your music onto it and skips the files it can't use, adds missing album
  covers, and rebuilds your Spotify playlists. Download it for
  [Windows](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAPManager.exe)
  or [Mac](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAP-Manager-macOS.zip).
- **📱 Control app** — the HAP Revival app for
  [iPhone](https://apps.apple.com/app/id6841986729) and
  [Android](https://play.google.com/store/apps/details?id=us.poulpe.haprevival) (both in review,
  coming soon). Until then, or on any other device, the web remote does the same from a browser,
  and on an **iPhone or iPad you can add it to the home screen** so it opens full-screen.
  [How to install it.](13-control-app.md)
- **📻 Internet radio** — Sony removed it from the app and from the front-panel menus,
  but never from the machine. The remote above plays any station again.
- **🔎 Your library** — browse artists, albums and tracks in that same remote, and tap
  one to play it.

There is a fifth thing, for the patient: a **health check of your whole collection** —
what is genuinely hi-res, which albums show a blank tile because they have no artwork,
which tracks are duplicated — and a tool that then opens the offending folder for you to
fix. It needs a one-off scan of your library that can take an hour or more, so it is
described on the [main page](REFERENCE.md#own-a-hap-start-here) rather than here.

> ✅ **Nothing here can break your device.** These tools only *read* information and
> control playback — the same things the buttons on the front panel already do.

→ Step-by-step music copying guide: [docs/12-music-sync.md](12-music-sync.md)
→ Put the remote on your phone: [docs/13-control-app.md](13-control-app.md)

---

## 4. How deep do I want to go?

There are three levels. **You can happily stay at Level 1 forever** — most people will.

```text
  Level 1 — I just listen     →  copy my music, use the remote, play the radio
  Level 2 — I tinker          →  audit my library, swap the hard drive, the settings
  Level 3 — I hack            →  open the case, build a new operating system
                                  (experts only — this is the rest of the repo)
```

**You can happily stay at Level 1 forever**, and the first half of the
[main page](REFERENCE.md#own-a-hap-start-here) is written for exactly that.

The mountain of technical pages — kernels, serial consoles, disk partitions — is **all
Level 3**. It exists so that, one day, the HAP can do modern streaming and run forever.
You never have to read a line of it.

---

## Mini-glossary — scary words, defused

The technical docs throw these around. Here's all you need to know:

| Word | In plain English |
|---|---|
| **DAC** | The hi-fi sound chip inside — the reason the HAP sounds so good. |
| **API** | The "remote-control language" the HAP speaks over the network. Our tools speak it for you. |
| **SMB** | The (old, fussy) way Windows copies files to the HAP. HAP Manager handles it so you don't have to. |
| **Firmware** | The HAP's built-in software — the part Sony froze in 2021. |
| **UART** | A tiny socket inside the case that experts use to get under the hood. Level 3 only. |
| **NAND** | The chip where the HAP keeps its own software. Level 3 only. |

---

## Where to go next

- Just want to **use** it? → grab [HAP Manager](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest) and the phone app ([iPhone](https://apps.apple.com/app/id6841986729), [Android](https://play.google.com/store/apps/details?id=us.poulpe.haprevival)), and read the [music guide](12-music-sync.md). You're done.
- Curious **why** the project exists? → the [README](REFERENCE.md#what-the-machine-is).
- Ready for **Level 3**? → the full [documentation index](REFERENCE.md#documentation). Take your time; it'll still be here.

*Welcome aboard. It's a music project pretending to be a software project — and you're here for the music.* 🎶
