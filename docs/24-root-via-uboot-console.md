# Root via the U-Boot console

A **non-destructive** path to a root shell on the HAP — no exploit, no eMMC short, no
firmware decryption. It depends on one thing only: being able to type into the serial
console. Everything else is proven from Sony's own GPL release.

## TL;DR

> If the UART console accepts input, root is a two-command affair — interrupt U-Boot's 3-second
> autoboot by pressing a key at power-on, then at the `=>` prompt:
>
> ```sh
> setenv bootargs console=ttymxc0,115200 root=/dev/mmcblk0p1 rootwait rw rootfstype=ext4 init=/bin/sh
> boot
> ```
>
> The kernel comes up straight into `/bin/sh` as **root**, before any login or init script.
> No password, because `init=/bin/sh` runs *instead of* `/etc/preinit`.

This reduces the entire root question to a single, tractable **hardware** problem — getting
input into the UART — covered in [`10-uart-console.md`](10-uart-console.md). It does **not**
require the eMMC dump of [`14-nand-extract.md`](14-nand-extract.md) or the i.MX6 serial-download
of [`19-imx6-serial-download.md`](19-imx6-serial-download.md); those remain alternatives for the
case where the console cannot be made to take input.

## Why it works — two facts from the GPL sources

Both come straight from Sony's published source (the complete GPL release, kept as a local mirror
alongside this repo with a full `GPL-MANIFEST.sha256`; it is not committed here — see the source
list at the end).

**1. U-Boot autoboot is interruptible, with no password.**
Sony's U-Boot adds the board `board/freescale/mx6_anap` and compiles it with:

```c
#define CONFIG_BOOTDELAY 3
```

(from `u-boot-2009.08.patch`). Three seconds of autoboot delay, and **no** `CONFIG_AUTOBOOT_KEYED`,
no `CONFIG_AUTOBOOT_STOP_STR`, no console password anywhere in the board config. Any keypress at
the console during those 3 s drops to the U-Boot `=>` prompt.

**2. The kernel takes its command line from the bootloader — nothing in the image overrides it.**
The ANAP kernel config (`target/linux/anap1g_p2/config-3.0`) has:

```text
# CONFIG_CMDLINE_BOOL is not set
# CONFIG_CMDLINE_FORCE is not set
```

With `CMDLINE_BOOL` unset, the compiled-in `CONFIG_CMDLINE` string is ignored and the kernel uses
the command line U-Boot hands it, verbatim. So `init=/bin/sh` placed in `bootargs` reaches the
kernel and is honoured — there is no baked-in `init=` that wins over it.

That is the whole trick. `init=/bin/sh` means PID 1 is a root shell; `/etc/preinit`, the OpenWrt
init, the login path and whatever Sony layered on top never run.

## After the shell: making it persistent over the network

Once at the `init=/bin/sh` prompt, the rootfs is mounted read-write (`rw` above). From there the
realistic objectives are:

- **Read the firmware AES key / the updater** off the live rootfs (the key that sealed the OTA
  `.bin` lives on the device, not in the blob — see [`07-firmware.md`](07-firmware.md)).
- **Turn on SSH for good.** The device already runs **dropbear**, and the GPL default config has
  `option RootPasswordAuth 'on'` and `option PasswordAuth 'on'`
  (`package/network/services/dropbear/files/dropbear.config`). What blocks SSH today is that root
  has no usable password — the GPL base-files ship `root:x:` in `/etc/shadow`. Set one from the
  shell (`passwd`, after remounting rw and running it under the device's own libc), **or** drop an
  `authorized_keys` into `/etc/dropbear/` — either gives a persistent root login over the network,
  no cable required thereafter.

> Do `sync` and either `exec /sbin/init` or power-cycle cleanly before unplugging, so the rootfs
> is left consistent.

## What this rules in and out

- **Failsafe is not a door.** Sony commented out the failsafe hook
  (`-boot_hook_add preinit_main failsafe_wait` → `#boot_hook_add …` in `openwrt_trunk.patch`), so
  the OpenWrt "press `f` for a root shell" route is disabled. The U-Boot route above does not need it.
- **The passwordless console shell is Sony-dependent.** Stock OpenWrt base-files would give a
  no-password root shell on the console (`askfirst:/bin/ash --login`, and `root:x:` satisfies
  `login.sh`), but whether that entry lands on `ttymxc0` depends on Sony's proprietary userland,
  which is not in the GPL release. The `init=/bin/sh` route is robust regardless of what Sony put
  in its inittab, because it runs before init.
- **Samba is not the way in.** The SMB1 `chain_reply` CVEs (CVE-2010-2063 / CVE-2012-0870) do apply
  to this Samba on version, but every public tool is x86-only and the target is ARMv7 — no practical
  turnkey path, and a blind heap overflow risks the player. See [`04-smb.md`](04-smb.md).

## Honest caveats — why this is "pending bench", not "done"

- `mx6_anap.h` defines two environments — a development/NFS one (`bootcmd=run bootcmd_net`, TFTP +
  nfsroot) and an eMMC one (`bootcmd=run bootcmd_mmc`); the shipped player uses the latter. Either
  way `CONFIG_BOOTDELAY 3` is the **compiled default**, used only if the device's *stored* env has
  no `bootdelay` of its own. It is very unlikely Sony set `bootdelay=0` (it would make service
  reflashing harder), but the stored env cannot be confirmed without the console or an eMMC dump.
- **Which U-Boot generation ships is not pinned down.** The `mx6_anap` board exists only in the
  `u-boot-2009.08.patch`, while [`02-software-stack.md`](02-software-stack.md) records the running
  loader as 2012.04.01 (the GPL also ships a *vanilla* `u-boot-2012.04.01` with no `anap` board). The
  argument above survives either way: the kernel-side fact (`CONFIG_CMDLINE_BOOL` unset ⇒ bootloader
  owns the cmdline) is the same ANAP `config-3.0` regardless of loader, and no U-Boot in the GPL set
  uses keyed/password autoboot — only the exact `bootdelay` of a hypothetical forward-ported 2012
  anap would be unverified.
- This whole path is gated on the UART console taking input. On our HAP-Z1ES the console is
  **silent and unpowered** at the factory header (2026-11-23); on a HAP-S1 @jimsmt measured TX at
  0.2 V. Resolving that is the prerequisite — [`10-uart-console.md`](10-uart-console.md).

So: the software side of root is, on the evidence, already solved. The remaining work is the one
electrical problem of the console, not an exploit.

## Sources

Sony GPL release for HAP-S1 / HAP-Z1ES (<https://oss.sony.net/Products/Linux/Audio/HAP-S1.html>),
mirrored locally with checksums:

- `u-boot-2009.08.patch` — `board/freescale/mx6_anap`, `CONFIG_BOOTDELAY 3`
- `openwrt_trunk.patch` → `target/linux/anap1g_p2/config-3.0` — `CONFIG_CMDLINE_BOOL` unset;
  `package/base-files/files/lib/preinit/30_failsafe_wait` — failsafe hook disabled
- `openwrt_trunk_35385.tar.gz` → `package/network/services/dropbear/files/dropbear.config`,
  `package/base-files/files/etc/{passwd,shadow}`, `.../bin/login.sh`

Related: [`10-uart-console.md`](10-uart-console.md) · [`19-imx6-serial-download.md`](19-imx6-serial-download.md) · [`14-nand-extract.md`](14-nand-extract.md) · [`07-firmware.md`](07-firmware.md) · [`04-smb.md`](04-smb.md)
