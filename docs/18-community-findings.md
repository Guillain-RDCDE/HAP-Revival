# Community findings

Verified contributions from HAP owners, folded into the record. Each entry is dated,
credited to its author, and cross-linked to the page where its detail lives. Findings are
reproduced here only after we have checked them ourselves; where we could not verify a
point, it says so.

---

## 2026-12-01 — @miofaccialibro (HAP-S1): Sony empties the radio menu, the radio still plays, and Spotify comes back as a station

Issues #10 to #13, from a HAP-S1 on `0019404R`, all through the player's own network interfaces,
nothing opened or flashed.

### 1. Since 30 November, Sony's list of music services is empty

The radio entry of the S1's menu and of Sony's phone app shows *"no service currently available"*.
The list both ask for first now comes back as an error:

```json
{"method": "getContentList", "id": 1, "params": [{"uri": "netService:audio"}], "version": "1.3"}
{"id": 1, "error": [41036, "There is no available service"]}
```

**Checked on our HAP-Z1ES on 1 December 2026**, same firmware: the same `41036`, and the
*Services musicaux* page of Sony's app is empty. So it is not one unit: it comes from Sony's side,
and it hits both models. We had never sent that call before, so we cannot date the change ourselves;
the owner dates it to 30 November.

**The radio itself still works.** On the same day, on our Z1ES, TuneIn asked by name
(`netService:audio?serviceName=tunein&path=/`) still lists its stations, and a station played live.
Only the way in through Sony's menu is gone. Our own tools ask TuneIn by name, so they are not
affected: see [`REFERENCE.md`](REFERENCE.md#3-play-internet-radio-which-sony-took-away).

### 2. Which streams the radio player accepts

The owner pointed `opml.radiotime.com` at a pass-through on their network, through a DNS server set
for the player alone in their router's DHCP reservation. The pass-through forwards everything to the
real TuneIn and only rewrites the stream URLs in the `Tune.ashx` answers. The player browses and
plays as before. Serving it different formats over http:

| Stream over http | On their S1 |
| --- | --- |
| MP3, up to 320 kbps | plays |
| AAC-LC (ADTS), 44.1 kHz, up to 512 kbps | plays |
| AAC-LC, 48 kHz, up to 576 kbps | plays |
| AAC-LC, 96 kHz | does not play |
| FLAC | connects, then drops the stream |
| WAV | does not play |
| WMA, WMA Pro, WMA Lossless (in ASF) | reads the header, never starts |

This answers the question left open in
[`../research/notes/2026-08-25-tunein-is-alive.md`](../research/notes/2026-08-25-tunein-is-alive.md):
FLAC radio is not possible this way, AAC up to 48 kHz and 576 kbps is. A true 512 kbps needs the
Fraunhofer FDK encoder (`fdkaac`); ffmpeg's built-in AAC encoder stops near 384 kbps. Not
reproduced here: our network gives no per-device DNS.

### 3. A station plays without `path`

`createPlayingListAndQuickPlay` with `uri: "netService:audio?id=<station id>&serviceName=tunein"`
and no `path` plays the station. **Checked on our HAP-Z1ES on 1 December 2026** (`s6553`). This
settles the open question in [`../research/api-method-catalog.md`](../research/api-method-catalog.md).

### 4. Spotify through the radio player

This is the first of the two routes in [`REFERENCE.md`](REFERENCE.md), done. The owner runs
Spotify's official headless Spotify Connect client, **Soloist** (published by Spotify in August
2026; it needs Premium and a key from the Spotify for Developers dashboard), in a Docker container
on their NAS. Its output is encoded to AAC at 512 kbps and served as a live station, which the
pass-through adds to the end of the player's TuneIn menu. Song titles show on the display (ICY
metadata), Spotify's volume slider sets the S1's volume with `setAudioVolume`, and pressing play in
Spotify wakes the player and tunes it in. Not yet reproduced here.

### 5. S1 readings through the API

- `audio.getVolumeInformation` v1.1 returns real values on an S1: `minVolume` 0, `maxVolume` 74,
  `mute` `"off"`, `step` 0. The range is readable from the API after all.
- `audio.setAudioVolume` v1.0 sets the S1's volume at once; the level is a string, `"0"` to `"74"`,
  and the result is `[0]`.
- `audio.getSoundSettings` v1.1 on an S1 returns `dseeHX`, `dsee`, `gaplessPlayback`,
  `toneControlBass`, `toneControlTreble`, `toneControlBypass` and `volumeNormalization`, with no
  `dsdRemastering` or `oversampling`. Bass and treble go from −10 to +10 in steps of 1.
- `system.getSupportedFileType` and `avContent.getStorageInformation` return `No Such Method` on
  the S1 too.
- With shuffle on, `…/v100/playqueue/tracks` lists the queue in the shuffled play order, so the
  entry after `playqueue_position` is the next track.

---

## 2026-11-29 — @PawelKorzec2008 (HAP-S1): the three DIAG screens we were missing, and a fourth S1 reading

Contributed in [issue #9](https://github.com/Guillain-RDCDE/HAP-Revival/issues/9). A fourth HAP-S1,
firmware `0019404R` (the issue form says *HAP-Z1ES*, but the player's own `hap.xml` says
`HAP-S1`, and so does every reading below). Read-only `curl` calls from a Windows PC on the same LAN,
plus five photos of the DIAG menu.

### 1. The three DIAG screens nobody had photographed

[`HELP-IN-5-MINUTES.md`](HELP-IN-5-MINUTES.md) asked for exactly three screens. This report has all
three, and each one matches the HAP-S1 service manual (pp. 35–36). Detail in
[`05-diag-modes.md`](05-diag-modes.md#diag-menu-contents).

- **Audio → Select Input** on an S1 lists `LINE1`, `LINE2`, `OPT`, `COAX` — the four inputs on the
  back of the S1. The manual adds that the volume and mute work while this screen is open, and that
  the chosen input is played through.
- **Ether** has two entries, *Network Info* and *Ping*. *Network Info* shows IP address, subnet
  mask, default gateway and **Linkup Speed** (`1Gbps` on his wired unit: the AR8035 PHY does
  negotiate gigabit). *Ping* pings the gateway and prints `ping to <gateway> : OK`. Unlike the Wi-Fi
  page, nothing on these screens is secret.
- **IR Learning** is shown greyed out and cannot be entered. That is what the S1 manual says too:
  *"This item cannot use in this unit."* The Z1ES manual, on the other hand, documents it fully
  (*IR out Check*, *Learning Check*): it tests the infrared output the Z1ES uses to drive an
  amplifier ([`17-amp-control.md`](17-amp-control.md)) and its learning of a remote's codes. The S1
  is the amplifier, so it has nothing to learn. Our reading, consistent with both manuals: IR
  Learning is a Z1ES-only feature.

### 2. S1 readings: the volume range is now a rule

- `volumelevel` read twice: `0`, then `74`, mute `off`. Fourth S1 with the same two values, after
  Amos, @djordjevich-droid and @thomasmomot.
- `tonecontrolbass` = `3`, `tonecontroltreble` = `4`, `tonecontrolbypass` = `off`. A positive value
  comes back without a `+` sign (`"3"`), where the setter documented from the Crestron module
  sends `"+3"`.
- `powerstate`, `playinginfo` (a paused FLAC from the internal disk, `source_type` `hdd`),
  `externalinput` (`none`) and `settings/sound/dsee` (`off`) answer exactly as on a Z1ES.

### 3. A shorter URL that also works

He read the tone settings as `…/v100/settings/tonecontrolbass`, without the `sound/` segment we
document. It works. We checked on our Z1ES the same day: `…/settings/dsee` and
`…/settings/sound/dsee` give the same answer. Both forms are accepted; noted next to the
settings list in [the Crestron module notes](../research/notes/2026-08-20-crestron-module-teardown.md).

---

## 2026-11-24 — @thomasmomot (HAP-S1): a third S1, a 500 that means "standby", and Spotify gone on the S1 too

Contributed in [issue #8](https://github.com/Guillain-RDCDE/HAP-Revival/issues/8). A third HAP-S1,
firmware `0019404R`, tested from a Mac on the same LAN with the read-only commands of
[`HELP-IN-5-MINUTES.md`](HELP-IN-5-MINUTES.md) (§1, §2, §4) and the Spotify checks of
[`REFERENCE.md`](REFERENCE.md#spotify-switched-off-by-sony-on-17-november-2026). Every request was
sent one at a time.

### 1. In standby, almost everything answers `500`

With the player in standby (`powerstate` = `off`), every `contentplayer` endpoint he tried except
`powerstate` returned **HTTP `500` Internal Server Error**: `playinginfo`, `externalinput`,
`settings/sound/dsee`, `volumelevel`, and the three tone-control settings. With the player on, all of
them returned `200`. So on an S1 a `500` can simply mean "the player is in standby", not "this
feature does not exist". Read `powerstate` first. Added to [`16-gotchas.md`](16-gotchas.md) §5.

### 2. S1-only reads: a third unit agrees

- `volumelevel` answers, range **0 to 74** (set to minimum, then maximum, on the unit itself; mute
  `off` both times). Third S1 with the same range, after Amos in August and @djordjevich-droid on
  2026-11-19.
- `tonecontrolbass` = `-3`, `tonecontroltreble` = `5`, `tonecontrolbypass` = `off`. These are the
  first non-default tone values we have seen read back, which confirms the values are signed
  integers in a string.
- `playinginfo` on a paused local album: `source_type` `hdd`, `repeat_mode` `all`, `shuffle_mode`
  `album`, and a `codec` block (`bit_width` 16, `sample_rate` 44100, `bit_rate` 814000) with an
  empty `codec_type`.

### 3. Spotify is switched off on the S1 too

The S1 still announces `_spotify-connect._tcp` over mDNS (instance `HAP-S1`, port 60200,
`CPath=/sony/spotifyConnect`), exactly like our Z1ES. And
`GET /sony/spotifyConnect?action=getInfo` returns the same
`{"status": 102, "spotifyError": 0, "statusString": "ERROR-BAD-REQUEST"}` with HTTP 200 — in
standby, then again with the player on, with and without `&version=2.9.0`. The 17 November cutoff
is therefore **not specific to the Z1ES**: both models now give the same answer.

Limit, as he wrote himself: there is no reading from before the cutoff, so we still cannot show the
`102` is new. Only the result is certain.

---

## 2026-11-24 — @jimsmt (HAP-S1): the console is alive on the S1, and the connectors are renumbered

Following up in [issue #6](https://github.com/Guillain-RDCDE/HAP-Revival/issues/6), @jimsmt reopened
a HAP-S1 and got the serial console working — the direct counter-case to our silent Z1ES bench on
2026-11-23.

### 1. The console header is the same part on both models, relabelled

Matched by Sony part number `1-573-768-21` (5-pin 1.5 mm, `3.3V / GND / RXD / TXD / DON`), the
console header is `CN4008` on the Z1ES and `CN4013` on the S1 — the very connector we probed. The
full S1-to-Z1ES connector map, and the traps (e.g. `CN4006` is a different connector on each model),
is in [`10-uart-console.md`](10-uart-console.md#connectors-are-renumbered-between-s1-and-z1es).

### 2. On the S1 the header is powered and emits a boot log

3.3 V present, RX/TX good — where our Z1ES header read 0 V. This supports the standing theory that
the console's 0 Ω links are unfitted on our MAIN board, or that it is a board revision.

### 3. But the live port still gives no shell

U-Boot is silent and will not break in, and the running Linux ignores all UART input — consistent
with an output-only console (no `getty`) and a near-zero U-Boot interrupt window. Further reason to
favour the [i.MX6 USB serial-download path](19-imx6-serial-download.md), which needs neither the
console nor U-Boot's prompt.
[Detail and reasoning](10-uart-console.md#what-the-s1-shows-that-the-z1es-did-not).

---

## 2026-11-19 — @djordjevich-droid (HAP-S1): the DIAG menu in full, and S1 API readings

Contributed in [issue #7](https://github.com/Guillain-RDCDE/HAP-Revival/issues/7), working
through [`HELP-IN-5-MINUTES.md`](HELP-IN-5-MINUTES.md) on a HAP-S1, firmware `0019404R`,
region **CEL**.

### 1. The DIAG menu, every page photographed

Ten photos of the factory DIAG menu, one of Special Mode. They show the top-level entries
Version Info, ID Info, LED/KEY, LCD/Others, HDD, Audio, Wifi, Ether, and every submenu. Our
previous list, copied from secondary sources, was wrong in its structure. Checked against the
Sony service manual (pp. 25–30), the photos match it line for line; the manual adds two entries
below the fold of the main menu, *IR Learning* and *Quit*. The corrected table is in
[`05-diag-modes.md`](05-diag-modes.md). New facts from it: the front-panel controller firmware
on an S1 (**uCON `049`**), the eMMC as the chip names itself (**`SAMSUNG M4G1FB`**), and the
disk model straight from the HDD page.

### 2. Special Mode: the same five entries

The S1's Special Mode shows *SMB Version* (set to `1.0 – 3.1.1`), *Clear Database*, *Reset to
Default Settings*, *Restore Previous Version* and *Restart* — exactly the list photographed on
a different unit in August. Two units now agree.

### 3. S1-only API calls answer

- `volumelevel` answers (`200`), with no `min`/`max` fields. Two reads gave `0` and `74` — the same
  range Amos measured on his S1 in August.
- `tonecontrolbass` = `0`, `tonecontroltreble` = `0`, `tonecontrolbypass` = `on`. First
  readings of tone control from an S1 owner's own hands; they confirm the setting names and
  value shapes documented from the Crestron module.
- `powerstate`, `playinginfo` (source `tunein`), `externalinput` and `settings/sound/dsee`
  answer exactly as on our Z1ES.

### 4. Internet radio works on a CEL unit

`hap_client.py radio-browse root` returns the full nine-folder TuneIn root (Local Radio,
Trending, Music, Sports, News & Talk, Talk, Podcasts, By Location, By Language) — the same tree
as on our French Z1ES. A second region, a second model, the same result.

### 5. A 2 TB hard disk in an S1, fitted by the owner

The DIAG HDD page shows a **WD20SPZX** (WD Blue, 2 TB, 2.5"), where the S1 ships with 500 GB.
Asked, @djordjevich-droid confirmed he swapped the disk himself. That makes two S1s running a
2 TB hard disk (the other one, a Seagate ST2000LM003, comes from Head-Fi). Added to the
compatibility list in [`06-hdd-swap.md`](06-hdd-swap.md).

---

## 2026-11-03 — @jimsmt (HAP-S1): the OTA firmware URL, and four findings alongside it

Contributed in [issue #6](https://github.com/Guillain-RDCDE/HAP-Revival/issues/6), with a
blog post written five years earlier:
<https://akb.pages.dev/posts/fix-sony-hap-s1-tunnein-https-playback-issue/> (Chinese).

### 1. The firmware blob is downloadable after all

For a HAP-S1 (China region), @jimsmt captured the OTA firmware URL years ago by sniffing
his router during a Network Update:

```text
http://hav.update.sony.net/HAP/PRD/1G/CN/10000201_4bcc0000.bin
```

**Verified still live on 2026-11-03** (`HTTP/1.1 200`, `Content-Length: 77776256`,
`Last-Modified: Wed, 13 Jan 2021`). The size — **77,776,256 bytes** — matches the
**19404R** payload listed in [`07-firmware.md`](07-firmware.md) to the byte, which is strong
evidence this blob *is* 19404R for the CN region.

**This supersedes the standing claim in [`07-firmware.md`](07-firmware.md)** that no copy of
any HAP firmware exists anywhere public. One does now, and it is in hand.

**Our analysis of the blob (2026-11-03).** It is encrypted, and the encryption has a clear
fingerprint.

Its Shannon entropy is **8.00 bits/byte** across the whole file; the byte histogram is flat;
there is no header, no magic bytes, no readable strings, and no footer. It is not merely
compressed — compressed data would still carry its container's magic bytes (gzip, xz, lz4,
zstd), and none are present.

More telling, the file length is an **exact multiple of 16 bytes** (4,861,016 blocks), and
**12,065 of those 16-byte blocks are duplicates** (one block recurs 106 times). For random
data that count would be essentially zero. Repeated ciphertext blocks are the signature of a
**block cipher in ECB mode** (likely AES): identical plaintext regions — such as the
zero-filled stretches of the filesystem — encrypt to identical ciphertext blocks.

The decryption key is **not** in the file. On these players it lives on the device, in the
updater that unpacks the blob. So without the key the blob stays sealed, and no amount of
analysis gets around that — which is the point of AES. The blob is therefore kept as the
*locked box*: the day a root shell yields the key (or the routine that uses it), it can be
decrypted offline. See the UART path in [`10-uart-console.md`](10-uart-console.md) and the
NAND route in [`14-nand-extract.md`](14-nand-extract.md).

### 2. Firmware rollback via Special Mode

With the player **off**, hold **HOME + POWER**; the player boots into a Special Mode that
offers a rollback to the *previous* firmware version. (This is distinct from the HOME + BACK
service/test mode documented in [`05-diag-modes.md`](05-diag-modes.md).) A clean, reproducible
way to step a unit back one firmware revision.

### 3. Why TuneIn radio broke: expired root certificates

@jimsmt diagnosed the dead-radio symptom with `tcpdump`: stations whose stream URL is
**https** fail with a network error, while **http** streams play. The cause is the player's
**stale root-certificate store** — it can no longer complete a modern HTTPS handshake. This
is a general finding: it affects *any* HTTPS the player attempts, not just radio.

His working fix, for reference: an **nginx** reverse proxy bound to `opml.radiotime.com` with
`subs_filter 'https' 'http'`, rewriting the stream URLs TuneIn returns, with the player
pointed at the proxy via the router's **dnsmasq**. This is a complement to the route already
documented here — the player speaks to TuneIn's public API in the clear, so one can answer it
the same way (see [`03-network-api.md`](03-network-api.md)).

### 4. A UART caution from the S1

Five years ago @jimsmt opened his HAP-S1 and probed its internal UART header: **VCC and RX
read a healthy 3.3 V, but TX measured only 0.2 V** — he suspected the debug transmit line had
been deliberately disabled. This was an *internal* header on a HAP-**S1**, not the
HAP-**Z1ES** rear-panel CN4007 route we document, so it is a caution, not a verdict.

Practical consequence for our UART work ([`10-uart-console.md`](10-uart-console.md)): when the
adapter is connected, **open the terminal before powering the unit on** and watch for the boot
log. If it scrolls, the console output is alive. If nothing comes out, **measure the TX pin at
rest** before assuming a wiring fault — the line may be gated as it was on his S1.

### 5. Sony's GPL source is still online — and shared across both models

@jimsmt's post points at <https://oss.sony.net/Products/Linux/Audio/HAP-S1.html>, confirmed
live on 2026-11-03. The page is titled **"HAP-S1, HAP-Z1ES(19404R)"** — one source bundle for
both players — and includes U-Boot 2012.04, the full OpenWrt trunk (build 35385),
Linux 3.0.35, Dropbear 2012.55, OpenSSL 1.0.2u, Samba 3.0.37, lighttpd 1.4.35, and a
`HowToBuild.txt`. The SoC is an NXP **i.MX6 Dual** (Cortex-A9). This matches and re-confirms
the Tier-1 entry in [`08-prior-art.md`](08-prior-art.md); the presence of Dropbear in the
build is why a root shell can enable SSH, and the i.MX6 boot ROM's serial-download mode is a
possible hardware route independent of the debug UART.

**Note:** a port scan of his S1 showed only **445/139** (SMB) and **60100 / 60300 / 60400**
(the JSON-RPC API) open, server `lighttpd` — **no port 22**. SSH is present in the firmware
but not listening by default, which is why device access is capped at the SMB and API surface
until a console yields root.
