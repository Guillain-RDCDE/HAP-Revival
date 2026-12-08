# eMMC dump → rootfs — the off-device extraction pipeline

[`docs/10-uart-console.md`](10-uart-console.md) gets you a root shell and the raw
partitions copied off the HAP; [`docs/19-imx6-serial-download.md`](19-imx6-serial-download.md)
reaches the same partitions over USB without the UART. **This page is the second
half**: turning that raw partition image into a browsable directory tree on your
PC — the Python control daemon, the init scripts, the library indexer, the DSP
firmware blobs.

The rootfs is an **ext4 partition on the eMMC** (`IC501`), `root=/dev/mmcblk0p1`.
Reading ext4 off-device is a solved problem: loop-mount it, or open it with `7z`
or `debugfs` where you have no loop device. No special parser, no MTD kernel
modules, no `jefferson`.

> **This page used to describe a NAND → JFFS2 → `jefferson` pipeline.** That was
> built on a wrong premise (a raw-NAND rootfs at `/dev/mtdblock2`, read off the
> GPL kernel config). The board has no NAND and no SPI-NOR — one eMMC holds
> everything, and its rootfs is ext4. The reasoning and why it was wrong are kept
> at the bottom of this page. Correction 2026-12-08, from @GAGA-mel
> ([#20](https://github.com/Guillain-RDCDE/HAP-Revival/issues/20)); see
> [`01-hardware.md`](01-hardware.md).

## TL;DR

```bash
# after you've pulled mmcblk0p1 off the HAP (docs/10 step 6, or docs/19):
sudo mount -o loop,ro rootfs_p1.img /mnt/rootfs    # Linux
ls -R /mnt/rootfs
```

## Step 1 — get the image off the HAP (recap from docs/10)

At the HAP's root shell, confirm the map then copy the rootfs out.
**Ready-to-paste** — pick the transport the device supports:

```sh
# On the HAP: confirm the partition map (expect the rootfs at mmcblk0p1)
cat /proc/partitions
cat /proc/cmdline       # expect root=/dev/mmcblk0p1

# (A) over Ethernet with netcat — fastest. PC first:
#     nc -l -p 9000 > rootfs_p1.img
dd if=/dev/mmcblk0p1 | nc <PC-IP> 9000

# (B) via the SMB share we can already read/write (no HAP-side net tools):
dd if=/dev/mmcblk0p1 of=/mnt/internal/internal/rootfs_p1.img
#   then pull rootfs_p1.img with any SMB client and delete it from the share
```

Grab **`mmcblk0p1`** (the rootfs) at minimum; ideally `dd` **every** partition —
and the whole `mmcblk0` — for a full backup before you ever write to the eMMC.
Reading is non-destructive.

## Step 2 — open it on the PC

On Linux (or WSL2 with a recent kernel that has a loop device), loop-mount it:

```bash
sudo mount -o loop,ro rootfs_p1.img /mnt/rootfs
ls -R /mnt/rootfs
```

Where you have no loop device (plain WSL2, or you'd rather not use root), extract
without mounting:

```bash
7z x rootfs_p1.img -o out/           # p7zip reads ext4 directly
# or, file by file, with the e2fsprogs userspace tools:
debugfs -R "rdump / out/" rootfs_p1.img
```

## What we're after in the extracted tree

| Path (expected) | Why it matters |
|---|---|
| the Python control daemon (web.py app under lighttpd) | the JSON-RPC API on :60200 — our reference for the Phase-4 daemon |
| `etc/init.d/*` | boot order; where we add `dropbear` and our daemon |
| dropbear binary + keys | already shipped (see [02-software-stack](02-software-stack.md)); enabling it at boot = persistent SSH root |
| `*/dspfw/*` (`adsp_21488.bin`, the CS48L10 fw) | the DSP firmware loaded over `/dev/forza` — see [15-forza-ioctl.md](15-forza-ioctl.md) |
| the library indexer | how the SQLite catalog ([09-disk-layout](09-disk-layout.md)) is built |
| proprietary GStreamer elements | the playback path we either keep or replace |

The rootfs is **writable ext4**, so once we have a shell, changes persist —
enable dropbear at boot, drop in our daemon. **Back up the full eMMC first**, and
do not `mmc write`/erase during the dump phase.

## Appendix — the old JFFS2 pipeline, and why it does not apply

Before the hardware was read off the service manual, this page assumed the rootfs
was a raw-NAND **JFFS2** image at `/dev/mtdblock2`, and shipped a tested extractor
for it: **[`research/tools/extract_rootfs.sh`](../research/tools/extract_rootfs.sh)**,
which runs [`jefferson`](https://github.com/onekey-sec/jefferson) (a pure-userspace
JFFS2 parser — no kernel modules, no root, needed because WSL2 ships no MTD
drivers). That script was validated end-to-end on 2026-06-05 against a **synthetic**
JFFS2 fixture (128 KiB eraseblock) — it round-trips files, symlinks and the tree.

None of it applies to this device:

- there is **no NAND chip** (the i.MX6 `NANDF_*` balls are "Not used" or GPIO), so
  there is no `/dev/mtdblock2` to `dd`;
- the rootfs is **ext4, not JFFS2**, so `jefferson` has nothing to parse — it would
  reject the image.

The script and its test fixture are kept for provenance and in case a *different*
Sony device in this family ever turns out to carry a real JFFS2 MTD. For the
HAP-Z1ES / HAP-S1, use the ext4 route above.

Related: [UART console](10-uart-console.md) · [i.MX6 serial download](19-imx6-serial-download.md) ·
[audio path](11-audio-path.md) · [Forza ioctl reference](15-forza-ioctl.md) ·
[software stack](02-software-stack.md)
