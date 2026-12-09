<!-- markdownlint-disable MD033 MD041 -->
<div align="center">

<img src=".github/social-banner.png" width="100%" alt="HAP Revival">

<p align="center"><a href="https://ko-fi.com/guillainrdcde"><img src="https://ko-fi.com/img/githubbutton_sm.svg" alt="Support me on Ko-fi"></a></p>

<br><br>

**Open software for the Sony HAP-Z1ES and HAP-S1.**

Sony shipped a 2014 audiophile masterpiece, then stopped writing software for it in January 2021.
The hardware still sings. This is the rest of the story.

<br>

**Already working:** get music onto it · [a phone remote](docs/13-control-app.md) · internet radio · browse, search and audit your library · repair its tags and artwork · [your Spotify likes as favourites](docs/20-spotify-to-favourites.md) · [your playlists rebuilt on the player](docs/21-playlists-and-hap-list.md).

<br>

[![Release](https://img.shields.io/github/v/release/Guillain-RDCDE/HAP-Revival?color=2ea043&label=HAP%20Manager&style=flat-square)](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest)
&nbsp;
[![Tests](https://img.shields.io/github/actions/workflow/status/Guillain-RDCDE/HAP-Revival/python-lint.yml?branch=main&label=tests&style=flat-square)](https://github.com/Guillain-RDCDE/HAP-Revival/actions/workflows/python-lint.yml)
&nbsp;
[![License](https://img.shields.io/badge/code-MIT-blue?style=flat-square)](LICENSE)

### Three things to install

| [HAP Manager](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest) | [HAP Revival for iPhone](apps/ios/README.md) | [HAP Revival for Android](apps/android/README.md) |
|:---:|:---:|:---:|
| The program for Windows and macOS. Copies your music, adds the missing album covers, rebuilds your Spotify lists, repairs the library, and starts the phone remote. It updates itself. | The remote in your pocket: now playing, your whole library, whole albums, playlists, covers. | The same remote for Android phones. |
| [**Windows**](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAPManager.exe) · [**macOS**](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAP-Manager-macOS.zip) | [**App Store**](https://apps.apple.com/app/id6841986729) | [**Google Play**](https://play.google.com/store/apps/details?id=us.poulpe.haprevival) |

HAP Manager replaces HAP Sync and HAP List: copies already installed become HAP Manager by themselves.

<br>

New here? [Start here](docs/START-HERE.md), five minutes, no jargon. &nbsp;·&nbsp;
For tinkerers: [the reference](docs/REFERENCE.md#own-a-hap-start-here) &nbsp;·&nbsp;
[how it works](docs/REFERENCE.md#under-the-hood) &nbsp;·&nbsp;
[every document](docs/00-overview.md)

</div>

<br>

> [!IMPORTANT]
> **🤠 WANTED — a dead Sony HAP, and the secret handshake to its USB port.**
>
> *Reward: eternal glory, the first root shell on a HAP, and — no joke — I pay the invoice.*
>
> We've hit an honest wall. Everything that *plays music* now works — the apps, the remote, the
> covers, the playlists, your Spotify likes rebuilt on the player. What's left is the real prize:
> **root** — opening the player's own software, so we can hand it back the things Sony switched off.
>
> To get there we have to read one chip: the **eMMC**, where Sony's firmware and its AES key live.
> The only credible door left is the i.MX6 boot ROM's **Serial Download mode, over the player's rear
> USB-A port**. The snag: the player won't offer that door on its own — it boots from its own chip.
> You have to make that chip **trip like a circuit breaker** — briefly interrupt the eMMC clock line
> (`R502`, 27 Ω on `SD4_CLK`, right next to the `IC501` eMMC on the MAIN board) at power-on, so the
> boot ROM finds nothing, shrugs, and falls through to USB. Full reasoning:
> [`docs/19-imx6-serial-download.md`](docs/19-imx6-serial-download.md).
>
> **We will *not* do this on a working player** — it's a physical short on a ~€2,000 machine that
> still sings, and one slip bricks it. So we're asking out loud, for two things:
>
> **1. A HAP to sacrifice. 🔪** &nbsp; Any **dead, broken or spare HAP-Z1ES or HAP-S1** — one that
> won't even power on is perfect, and a bare **MAIN board** is plenty. The firmware is shared between
> both models, so **a single dump frees every owner in the world.** From anywhere on the planet:
> **I pay for the unit and the shipping.**
>
> **2. The secret handshake. 🤝** &nbsp; Have you forced a HAP (or a close Sony i.MX6 audio board)
> into Serial Download mode? Do you know **how the factory or a service centre reflashed these
> boards** — a USB jig, a test pad, the exact timing of that `R502` short? Tell us. Confirmed
> trigger, the real series resistor, the factory procedure — any of it moves this forward.
>
> **→ Reach us:** open an issue on this repo, or write **[guillain@poulpe.us](mailto:guillain@poulpe.us)**. Bring photos, a
> multimeter reading, or a dead HAP. Especially a dead HAP.

<br>

> [!CAUTION]
> **Sony switched off Spotify on the HAP-Z1ES and the HAP-S1 on 17 November 2026.**
>
> No firmware, no warning on the player, no replacement: a support notice, and Spotify Connect is
> gone from a high-end machine that still works perfectly. For many owners, Spotify was what this
> player was for. For the person who runs this project, it was 98% of all listening. The player
> still announces itself on the network as a Spotify device, but it no longer answers, so it has
> vanished from the Spotify app. Your own files and internet radio are not affected.
>
> We think this is a shameful way to treat the people who bought these players. It only makes us
> more determined to open the player up and put Spotify back on it ourselves. What we measured,
> what you can do today (including [finding your Spotify likes on the player's disk](docs/20-spotify-to-favourites.md)),
> and what we are doing about it:
> [Spotify, switched off by Sony](docs/REFERENCE.md#spotify-switched-off-by-sony-on-17-november-2026).

<br>

---

<!-- opening -->
> Sony stopped supporting its high-end music players in 2021. This keeps them alive and improving, on your own network.
>
> The device protocol reverse-engineered; a sync tool that updates itself, a phone remote, internet radio, library audit and tag repair; nothing leaves your network.
>
> A legacy system kept in service without its vendor. Part of the work of [Guillain d’Erceville](https://github.com/Guillain-RDCDE), forward deployed engineer.
<!-- opening -->

<br>

## More

**[Reference](docs/REFERENCE.md)** — getting started with a HAP, installing, how it works under the hood, the supported devices, the tools, and the full documentation index.

## License

Code (`tools/`, `tests/`, `api-spec/examples/`) is [MIT](LICENSE). Documentation and research
notes (`docs/`, `research/` and every other Markdown file) are [CC BY-SA 4.0](LICENSE-docs).
Not affiliated with Sony.

<br>

## Acknowledgements

**Amos**, who in one week contributed the Crestron module, measurements from a HAP-S1 this project
does not own, a firmware version nobody had recorded, and the two file names that led to the front
panel API. **Saschko**, for a second region's TuneIn tree. And the HAP owners on the Steve Hoffman
forums whose posts made several of these threads findable at all.
