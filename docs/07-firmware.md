# Firmware

What we know — and don't know — about the on-device firmware.

## Current state

| Version | Released | Size | Notes |
|---|---|---|---|
| **19404R** | 2021-01-14 | ~77.8 MB (77,776,256 bytes) | **Latest. Sony has shipped nothing since.** |
| 19226R | ~2019 | ~similar | |
| 18777R | ~2018 | ~similar | Introduced the Special Mode SMB selector |
| 18444R | ~2017 | ~similar | |
| **18120R** | ~2016–17 | unknown | **Newly identified 2026-08-22**, seen as the *Previous Version* in a real unit's downgrade dialog ([`05-diag-modes.md`](05-diag-modes.md)). Not on any Sony page we have found. We used to want it to find out when the `/sony/contentdb/v100` library API died; that question is void — the API is alive on 19404R too ([2026-08-29](../research/notes/2026-08-29-contentdb-was-never-dead.md)). |
| earlier | 2014–2016 | | Multiple incremental releases |

Each version is distributed as a single binary blob (extension reportedly `.SonyAP` or similar; format not publicly documented). The firmware updater on the device consumes this blob; **no one outside Sony has documented its container format**.

## The firmware blob — one copy is now in hand (updated 2026-11-03)

> **A working OTA URL has been contributed, and the CN 19404R blob is now downloaded.**
> On 2026-11-03 @jimsmt supplied the HAP-S1 (China) update URL
> (`http://hav.update.sony.net/HAP/PRD/1G/CN/10000201_4bcc0000.bin`,
> [issue #6](https://github.com/Guillain-RDCDE/HAP-Revival/issues/6)); it is still live, and its
> size — 77,776,256 bytes — matches the 19404R payload in the table above to the byte. This
> **supersedes** the earlier finding (2026-06-03) that no public copy existed, and it confirms the
> "static file on a public CDN, fetchable with `curl`" hypothesis below. The blob is encrypted
> (an AES-ECB signature; the key is not in the file), so it stays sealed until a root shell yields
> the key. This AES lock is not an obstacle to the planned root route — it is its target; why
> neither the firmware signature nor secure boot blocks a read-only eMMC dump is set out in
> [`19-imx6-serial-download.md`](19-imx6-serial-download.md#two-protections-two-paths--and-why-neither-blocks-the-dump).
> Full analysis and the four other findings from that report are in
> [`18-community-findings.md`](18-community-findings.md).

The reconnaissance below (2026-06-03) is kept for context: no copy of any HAP-Z1ES/HAP-S1 firmware
was found then on archive.org, GitHub, or the Japanese/Chinese modding communities (see
[`research/notes/2026-06-03-os-acquisition-recon.md`](../research/notes/2026-06-03-os-acquisition-recon.md)).
What changed is that the blob turned out to be directly addressable on Sony's CDN after all.

The device fetches updates **over the air**: Settings → Network Update pulls the blob directly from
Sony's update servers (`info.update.sony.net`) and applies it. The regional "download" support pages
below are **information pages only** — they describe the on-device Network Update procedure and do
**not** expose a downloadable file (verified across UK / Asia / Canada / Japan / China; even Sony
China's `service.sony.com.cn/download/firm/…` is network-update-only). The "~77.8 MB" figure is the
OTA payload size, not a clickable link.

- **UK**: <https://www.sony.co.uk/electronics/support/audio-components-hdd-audio-network-audio-players/hap-z1es/downloads/00017123>
- **Asia**: <https://www.sony-asia.com/electronics/support/downloads/00017124>
- **Canada**: <https://www.sony.ca/en/electronics/support/audio-components-hdd-audio-network-audio-players/hap-z1es/downloads/00017125>

**Why nobody ever mirrored it:** the HDD-swap modding scene never needed the blob — the OS lives on
the internal eMMC, so a blank replacement drive re-initializes on-device via factory reset (~5 min),
restoring firmware + bundled music from the on-board flash. (If anyone captures the OTA blob,
[`ma1co/fwtool.py`](https://github.com/ma1co/fwtool.py) is the likely unpacker for Sony's
`.SonyAP`/FDAT container.)

### The update host is alive, and it is a plain file server (2026-08-21)

That "the realistic path is an eMMC dump" conclusion now looks too pessimistic. Probing
`info.update.sony.net` — no device involved, no credentials:

| Fact | Value |
|---|---|
| Resolves | `23.194.190.156`, `.147` via `info.update.sony.net.edgesuite.net` — **Akamai** |
| TLS certificate | Valid, `CN=info.update.sony.net`, Sony Global Manufacturing & Operations, **renewed 2025-12-04**, expires 2027-01-04 |
| Plain HTTP | **Works.** `GET http://info.update.sony.net/` → `404`, and **no redirect to HTTPS** |
| `Server:` | **`AkamaiNetStorage`** |
| Body at `/` | `Not a file` |
| `Accept-Ranges` | `bytes` |

Three things follow. Sony is **still paying to renew that certificate in December 2025**, so the
update infrastructure is maintained, not abandoned. `AkamaiNetStorage` plus `Not a file` means the
origin is a **static file store**, not an application — give it a valid path and it hands back a
file. And it serves that file over **plain HTTP with range support and no HTTPS redirect**, which is
what you would expect a 2014 device running Linux 3.0.35 to require.

**So the blob is very likely a static file on a public CDN, fetchable with `curl`, if we learn its
path.** That is a different problem from "dump the eMMC over UART" — and a much smaller one.

> **Confirmed 2026-11-03.** That is exactly what it turned out to be: the URL contributed in
> [issue #6](https://github.com/Guillain-RDCDE/HAP-Revival/issues/6) is a plain-HTTP path on
> Sony's Akamai store (`hav.update.sony.net`), fetched with `curl`, no device involved. See
> [`18-community-findings.md`](18-community-findings.md).

We do **not** know the path, and we will not find it by guessing at someone else's CDN. The way to
learn it is to capture one update check from a real device (see below). If the version string turns
out to be part of the path, older firmwares may be directly addressable too — worth having for the
archive, though **no longer for the `contentdb` API**: that API is alive on 19404R and always was
([2026-08-29](../research/notes/2026-08-29-contentdb-was-never-dead.md)).

The UART/eMMC route ([`10-uart-console.md`](10-uart-console.md)) remains the way to get the
*running* system and the proprietary userland. This CDN route, if it works, gets us the *shipped
image* — cheaper, and with zero risk to hardware. Try it first.

### Correction (2026-09-26): the device checks `ssm1.internet.sony.tv`, and the path is not discoverable

Two things changed the picture above. First, capturing the player's own update traffic on
2026-09-26 (behind a Mac acting as its router) showed the device does **not** talk to
`info.update.sony.net` for the check — it goes to **`ssm1.internet.sony.tv`** (with `ssm2` as
failover), over **cert-pinned HTTPS**, so the request path is invisible in the capture, and a
man-in-the-middle is refused (`TLSV1_ALERT_UNKNOWN_CA` — the player validates the chain). The one
cleartext artefact is a reachability canary at `http://ssm1.internet.sony.tv/HA/index.xml` →
`<rule>We must use time as a tool, not as a crutch.</rule>` (97 bytes).

Second, probing `ssm1` directly on 2026-09-26 as a normal client (no MITM needed to *read* a public
file) settles whether the manifest path is guessable — it is not:

| Host | `/HA/index.xml` | anything else under `/HA/…` | Server |
|---|---|---|---|
| `ssm1.internet.sony.tv` | `200` (the canary) | **`403` on every path tried** | nginx |
| `ssm2.internet.sony.tv` | no response | no response | (failover, down when tested) |
| `info.update.sony.net` | `404` | `404` | Akamai NetStorage |

The blanket `403` on `ssm1` (versus a `404` for a path outside the tree, e.g. `/GET5/HA/`) is a
deliberate deny: the host serves the canary and nothing else to anonymous clients. So the version
manifest that names the blob is either inside the pinned TLS request (uncapturable) or behind that
deny (unguessable), and the blob store answers only to an exact path we do not have.

**Revised conclusion — firmware acquisition converges with the UART work, it is not independent of
it.** We cannot decrypt the player's TLS (its cert validation is sound), and we cannot guess the
path. But the blob is a static file a normal HTTPS client can fetch with no cert obstacle once the
path is known — and the path (plus any request parameters the check sends) is written in the
device's own updater config on the rootfs. So the clean route is: **get root over UART → read the
update URL/parameters the daemon uses → fetch the manifest and blob ourselves as an ordinary
client → unpack with `fwtool.py`.** Root unlocks the *running* system and the *shipped image* in one
move. Blind CDN probing is closed; do not spend more time on it.

### Next step: capture one update check (zero risk)

On a device already running the latest firmware, trigger **Settings → Network Update** while
capturing its traffic. There is nothing newer than 19404R, so the check finds no update and nothing
is written to the device — but the request itself reveals the host and whether the device speaks HTTP
or HTTPS.

**Done on 2026-09-26, and it revealed the host but not the path** (see the correction above): the
check is cert-pinned HTTPS to `ssm1.internet.sony.tv`, so the capture shows *that* the device checks
and *where*, but not the manifest path — that is inside the TLS. So the capture was necessary to
correct the host, but it is **not** the whole unlock after all; reading the path from the rootfs over
a UART root shell is. The reconnaissance below is kept for the record.

**Why this still needs a real capture, and blind guessing does not work.** The path is opaque. On
2026-08-30, `info.update.sony.net` was probed with every obvious HAP pattern — `/HAP-Z1ES/`,
`/GET5/HAP-Z1ES/`, `/HAP-Z1ES/pkg_info.xml`, `/HAP-Z1ES/0019404R/`, and a dozen more — and every one
returned a genuine Akamai `404 Not found`. The host is alive (that is a real answer, not a timeout),
but the manifest path is not guessable. Contrast the TuneIn side of the same original capture goal,
which *was* answerable from the public API without any capture (see
[`../research/notes/2026-08-25-tunein-is-alive.md`](../research/notes/2026-08-25-tunein-is-alive.md)):
the firmware OTA path has no such public shortcut, so this is now the **only** thing the capture is
still needed for.

**And the capture itself is currently blocked on this network.** The clean route — advertise a
logging DNS resolver over DHCP — needs the router to distribute a custom DNS server, which this
Livebox does not offer (confirmed 2026-08-30: the DHCP tab exposes only the address range, and the
DNS tab only names local devices).

**ARP redirection from a PC on the same LAN has been tried, and does not work.** On 2026-08-31, for
the radio experiment, a Windows PC redirected the player's traffic with npcap and answered its DNS
queries. The player accepted the forged answers but never opened a single TCP connection to the PC:
its 2014 network client fell into a storm of repeated DNS lookups instead
([write-up](../research/notes/2026-08-25-tunein-is-alive.md#update-2026-08-31--the-interposition-was-attempted-and-the-player-refused-it)).
The route that remains is a machine that genuinely *routes* the player's traffic: a Linux box, a
Mac or a Raspberry Pi acting as its gateway, over Wi-Fi or with an Ethernet cable and connection
sharing. None is hard, but each needs a piece we do not have to hand, and the firmware image is no
longer on the critical path now that the front panel is scriptable.

## GPL source code (what Sony is legally required to publish)

This is the big one. Because the firmware contains GPL-licensed software (the Linux kernel, BusyBox, Samba, etc.), Sony must publish the source code for those components. They do, at:

- **Index page**: <https://oss.sony.net/Products/Linux/Audio/HAP-S1.html> (covers HAP-S1 and HAP-Z1ES — they share a page)
- **Older firmwares**: <https://oss.sony.net/Products/Linux/Audio/HAP-S1_19226R.html>, `.../HAP-S1_18777R.html`, `.../HAP-S1_18444R.html`
- **Tarball CDN**: `https://prodgpl.blob.core.windows.net/download/Audio/HAP-S1, HAP-Z1ES(<ver>)/<package>.tar.<ext>` — note the literal space and parentheses in the path; URL-encode when scripting.

### What's included in the GPL drop

- Linux 3.0.35 source + Sony patch
- U-Boot 2012.04.01 source + Sony patch (and an older 2009.08 patch)
- BusyBox, dropbear, dnsmasq, samba, lighttpd, OpenWrt scripts (procd, netifd, ubus, uci, libubox)
- ALSA, FLAC, libvorbis, GStreamer 0.10.36 + base/good/bad/ugly/python plugins + `gst-fsl-plugins`
- `imx-lib` (Freescale userland)
- Python 2.7.3, `web.py` 0.37, `pyOSC`
- SQLite, Tokyo Cabinet, MediaInfo
- DirectFB 1.4.17
- bluez, dbus
- **`forza_snd_driver.tgz`** — the Sony-custom ALSA kernel driver. **This is the most valuable single file in the bundle.** Reading it gives us the FPGA/DSP/DAC programming model.

### What's NOT in the GPL drop

These are Sony's proprietary application-layer pieces:

- The control daemon (`hapmcr` or whatever it's called internally).
- The custom GStreamer playback elements (DSD playback, gapless, DSEE-HX upscaler).
- The UPnP daemon serving `MusicConnect:1` and the iOS-app-facing protocol.
- The library indexer.
- The firmware-update tool.
- The FPGA bitstream.

To recover those, we extract them **from the running device** — `dd` the eMMC rootfs over a UART
root shell (see [`10-uart-console.md`](10-uart-console.md)), or read it over USB without the UART at
all via the i.MX6 serial downloader ([`19-imx6-serial-download.md`](19-imx6-serial-download.md)). We
deliberately do **not** depend on the firmware blob, because it is unobtainable (above).

## The realistic acquisition path: eMMC dump, not blob unpack

Since the `.SonyAP` blob cannot be downloaded, the green-field opportunity is the **eMMC dump**, which
yields the same proprietary pieces (control daemon, GStreamer elements, indexer) as *live files* with
no container to reverse:

1. Get a root shell — UART (pinout + procedure: [`10-uart-console.md`](10-uart-console.md)) or the
   USB serial-download route ([`19-imx6-serial-download.md`](19-imx6-serial-download.md)).
2. `cat /proc/partitions` to read the live map, then `dd if=/dev/mmcblk0p1 of=…` (and any other
   partition). The rootfs is an **ext4 partition on the eMMC** — loop-mount it off-device.
3. Document findings in `research/notes/` with sizes + SHA-256 for reproducibility.
   **Do not commit dumped proprietary contents.**

**Only if someone ever captures the OTA blob** (e.g. by intercepting a Network Update) does the
classic unpack apply — and even then it may be encrypted/signed:

```bash
binwalk -B HAPZ1ES_19404R.SonyAP            # identify the container
binwalk -e HAPZ1ES_19404R.SonyAP -C out/    # try to extract
```

Look for tar / squashfs / ext / jffs2 / gzip-xz-lzo streams, ELF headers, signature blocks, and
U-Boot legacy image headers (`uImage` magic `0x27051956`). The format is undocumented;
[`ma1co/fwtool.py`](https://github.com/ma1co/fwtool.py) (Sony camera firmware tool, same container
family) is the candidate unpacker. If it's encrypted, the key would have to come from the running
rootfs — i.e. you need the UART shell anyway.

## Partition layout (best current understanding)

- **HDD — confirmed 2026-06-02** (direct disk read, see [`09-disk-layout.md`](09-disk-layout.md)): two ext4 partitions only — `/data` (3 GB, SQLite catalog) and `/mnt/internal` (928 GB, music). **No rootfs, no swap.** The `HAP_Internal` SMB share exposes `/mnt/internal/storage`.
- **On-board flash — one eMMC, `IC501` (4 GB Samsung `KLM4G1FE3B`)**, on the i.MX6's uSDHC4 bus. U-Boot, kernel and rootfs all live here; the rootfs is an **ext4 partition, `root=/dev/mmcblk0p1`** (the ANAP U-Boot bootargs — [`19-imx6-serial-download.md`](19-imx6-serial-download.md)). Console `ttymxc0,115200`.
  - **Correction (2026-12-08).** This block used to predict an **SPI-NOR `M25P32` (4 MB)** on SPI0/CS1 plus a separate **raw-NAND** rootfs (`/dev/mtdblock2`, JFFS2), derived from the GPL kernel config. Both were artefacts of the config, not the board: the service-manual BOM lists no `M25P32`, the i.MX6 `NANDF_*` balls are "Not used" or GPIO, and `CONFIG_CMDLINE_BOOL` is **not set** (verified in `target/linux/anap1g_p2/config-3.0`), so the compiled-in `CONFIG_CMDLINE` — which does carry `root=/dev/mtdblock2 rootfstype=jffs2` — is ignored entirely and the kernel uses the command line U-Boot supplies (`root=/dev/mmcblk0p1`). This same fact is what lets `init=/bin/sh` in `bootargs` reach the kernel, see [`24-root-via-uboot-console.md`](24-root-via-uboot-console.md). Flagged by @GAGA-mel ([#20](https://github.com/Guillain-RDCDE/HAP-Revival/issues/20)), re-checked against the service manual. See [`01-hardware.md`](01-hardware.md).

The exact partition table is confirmed the moment we have shell:

```bash
cat /proc/partitions
ls -l /dev/mmcblk*  # eMMC: boot partitions + user area
mount
df -h
```

## Recovery considerations

For Phase 4 (custom userland), the safety net is:

1. **Before flashing anything**, sector-clone the HDD to a spare drive (see [`06-hdd-swap.md`](06-hdd-swap.md) — Procedure A).
2. **Before modifying SPI flash contents**, dump the existing SPI flash via U-Boot serial command or via the SoC's recovery mode (if accessible).
3. **Never** push a flash modification that hasn't been tested under U-Boot bringup-only first.

The HAP has no documented recovery USB stick / recovery partition mechanism. The only way back from a bricked SPI flash is a JTAG re-flash. Plan accordingly.

## Crestron module (a quasi-official protocol artefact)

Crestron sells a control module for the HAP-Z1ES, last updated 2016-07-26:

- <https://applicationmarket.crestron.com/sony-hap-z1es/>

**Obtained and analysed 2026-08-20** (contributed by Amos) — see
[`research/notes/2026-08-20-crestron-module-teardown.md`](../research/notes/2026-08-20-crestron-module-teardown.md).

Its relevance to *firmware* specifically: the Help PDF names the vendor firmware it was written
against, **`0017310R`**. The module is built entirely on the `/sony/contentdb/v100` REST library API,
which on our `19404R` unit is a registered route whose handler never answers — while its sibling
`/sony/contentplayer/v100` still works. A whole library API therefore appears to have been
**withdrawn between `0017310R` and `19404R`**.

That is the first concrete evidence that an older firmware is functionally *richer* than the last
one, and it raises the value of two open questions: whether any `0017310R` image survives anywhere,
and whether the HAP will accept a downgrade. Both are unanswered.

## License note

Sony firmware is Sony's intellectual property. The GPL source bundle (oss.sony.net) is the only part Sony is legally required to release, and it's explicitly licensed under their respective open-source licenses.

**This project does not redistribute Sony firmware blobs or extracted proprietary contents.** Recipes, analysis notes, and the GPL source bundle (which Sony itself publishes) are all fair game. Decompiled proprietary binaries are not.
