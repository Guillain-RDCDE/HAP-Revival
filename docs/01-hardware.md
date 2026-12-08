# Hardware

What's actually inside the Sony HAP-Z1ES / HAP-S1 chassis.

## Main application SoC

**NXP / Freescale i.MX6 Dual @ 1 GHz** — dual ARM Cortex-A9 with NEON.

- Part number on the board: `IC101 = MCIMX6D5EYM10AC` (per Sony service manual, schematic legend).
- This is the chip that runs the Linux 3.0.35 kernel, the lighttpd HTTP server, the Python control daemon, and the Samba file server.
- The Freescale i.MX6 family was the standard high-end embedded ARM platform circa 2013–2015 — common in industrial control, in-vehicle infotainment, and high-end set-top boxes.

There is a **secondary housekeeping microcontroller** on the U-COM board:

- `IC7002 = MB9AF156NPMC-G-JNE2` (Cypress / Spansion / Fujitsu, ARM Cortex-M3).
- Drives the front panel buttons, the IR receiver, the rotary encoder, the standby power management.
- Does **not** run Linux. Communicates with the i.MX6 over an internal serial link.

## Audio pipeline

This is the part Sony invested in. The Linux SoC does not touch the audio sample stream after it leaves I²S — everything from there is dedicated silicon.

```text
                                        I²S
   ┌───────────────┐    audio data     ┌───────────────────┐
   │  i.MX6 (Linux │ ──────────────────▶│  Sony FPGA        │
   │  + GStreamer  │                   │  (closed bitstream│
   │  + forza_snd) │                   │   — IC001)        │
   └───────────────┘                   └────────┬──────────┘
                                                │
                                                ▼
                                     ┌────────────────────┐
                                     │  Analog Devices    │
                                     │  SHARC DSP (IC601) │
                                     └────────┬───────────┘
                                              │
                                              ▼
                            ┌─────────────────┴─────────────────┐
                            │                                   │
                            ▼                                   ▼
                ┌────────────────────┐              ┌────────────────────┐
                │  PCM1795 (L mono)  │              │  PCM1795 (R mono)  │
                │  (Burr-Brown / TI) │              │  (Burr-Brown / TI) │
                └─────────┬──────────┘              └─────────┬──────────┘
                          │                                   │
                          ▼                                   ▼
                  ┌──────────────┐                    ┌──────────────┐
                  │ Analog L out │                    │ Analog R out │
                  └──────────────┘                    └──────────────┘
```

- **FPGA**: an **Altera** part (confirmed from the Forza driver's PCI id `0x1172:0xE001`), referenced in the service manual as Altera EP4CGX30 (Cyclone IV GX). It sits on the i.MX6's **PCI Express** bus — the SoC DMA's audio into the FPGA's FIFO — and owns the master clock domain feeding the DSPs + DACs. See the full decoded pipeline in [`11-audio-path.md`](11-audio-path.md).
- **DSP**: **two** DSPs, confirmed 2026-06-02 from the GPL `forza_snd_driver` source file names:
  - **Analog Devices ADSP-21488** SHARC (`adsp_21488.c`) — the main audio DSP (DSEE-HX / DSD remastering likely run here).
  - **Cirrus Logic CS48L10** (`cdsp_cs48l10.c`) — a second/"cdsp" audio DSP.
- **DACs**: 2× Burr-Brown / TI **PCM1795** in mono mode — one per channel. The PCM1795 is a stereo DAC; running it in mono is a luxury that improves channel separation and pushes the noise floor down.

## Ethernet

- PHY: **Atheros AR8035** (10/100/1000 Mbps). A wired S1 shows *Linkup Speed* `1Gbps` in DIAG → Ether (2026-11-29), so gigabit is really negotiated.
- Two MAC addresses on the device: one for Ethernet, one for Wi-Fi. The UPnP UUID is derived from the Wi-Fi MAC.

## Storage

- **Internal**: 1 TB 2.5" SATA HDD (factory). Holds **only data** — the music library (`/mnt/internal`) and the SQLite metadata catalog (`/data`). **Not the rootfs** (confirmed by direct disk read 2026-06-02; see [`09-disk-layout.md`](09-disk-layout.md)).
- **Maximum supported internal**: 2 TB (MBR limit on Sony's firmware).
- **External**: USB drives up to 4 TB — our reference HAP-Z1ES on firmware 19404R plays from `storage:usb1` daily, confirmed working.
- **The OS lives on on-board flash, not the HDD.** There is exactly **one** flash chip on the MAIN board: **`IC501` = Samsung `KLM4G1FE3B-B001T03`, a 4 GB e·MMC** (the schematic block labels it "FLASH MEMORY"; it is the only flash part in the service-manual BOM). U-Boot, the kernel and the rootfs all live on it, reached over the i.MX6's **uSDHC4** bus (`SD4_CLK` / `SD4_CMD` / `SD4_DAT[0:7]` → `mmc dev 3`). The rootfs is an **ext4 partition, `root=/dev/mmcblk0p1`** (the bootargs the ANAP U-Boot actually passes — see [`19-imx6-serial-download.md`](19-imx6-serial-download.md)).
  - This is why HDD swaps don't brick the bootloader, and why factory-reset works regardless of disk state. See [`06-hdd-swap.md`](06-hdd-swap.md) and [`10-uart-console.md`](10-uart-console.md).
  - **Correction (2026-12-08).** Earlier revisions of this page put U-Boot + kernel on a separate **SPI-NOR `M25P32` (4 MB)** and the rootfs on a separate **raw-NAND** chip (`/dev/mtdblock2`, JFFS2). Both were wrong — artefacts of reading the GPL *kernel config* (a generic `M25P80` SPI driver was compiled in, and `CONFIG_CMDLINE` carried `root=/dev/mtdblock2 rootfstype=jffs2`) instead of the board. The BOM lists no `M25P32`; the i.MX6 `NANDF_*` balls are "Not used" or repurposed as GPIO (resets, LED drive, learning-circuit power), so the GPMI controller drives no NAND. The single eMMC holds everything. Flagged by @GAGA-mel ([#20](https://github.com/Guillain-RDCDE/HAP-Revival/issues/20)) and re-checked against our own service-manual copy (BOM p113, schematic sheet 45, ball list p75–77).

## Front panel

- Color LCD driven by **DirectFB 1.4.17** (no X11, no Wayland, direct framebuffer).
- Rotary encoder + 6 hardware buttons (POWER, HOME, BACK, OPTIONS, MENU/PLAY, and the encoder click) handled by the U-COM Cortex-M3.
- IR receiver for the supplied RM-ANU183 remote.

## Power

- Linear power supply with separate transformers for the analog and digital sections (HAP-Z1ES — true dual mono).
- HAP-S1 adds an integrated amplifier: **2× LM3876** chipamps + **NJW1194** electronic volume.
- HAP-S1 headphone amp is reportedly **a 400 Ω resistor on the speaker output** — confirmed by Amir Majidimehr (Audio Science Review, [HAP-S1 measurements thread](https://www.audiosciencereview.com/forum/index.php?threads/sony-hap-s1-review-network-amp.6921/), Feb 2019). One of the few cost-cutting decisions visible in the product.

## Debug interfaces

Per the HAP-S1 service manual ([`manuals/sony-service-manual-hap-s1.pdf`](manuals/sony-service-manual-hap-s1.pdf), same architecture as HAP-Z1ES):

- **JTAG**: TDO, TMS, TDI, TCK pins on IC101 — present in the IC101 pin table but marked "Not used".
- **UART console**: **identified 2026-06-03 from the IC101 pin-function table** (service manual p75–79). The Linux/U-Boot console is the i.MX6 **UART1** (`ttymxc0 @ 115200 8N1`):
  - **ball M1 = `CSI0_DAT10` = console TX** ("Transmit data output terminal")
  - **ball M3 = `CSI0_DAT11` = console RX** ("Receive data input terminal")
  - (Separately, `CSI0_DAT12/13` is the UART to the U-COM Cortex-M3, and `CSI0_DAT14/15` to the remote-commander learning block — *not* the console.)
  - Boot-mode straps are hardwired for **internal boot from the eMMC** — `BOOT_MODE[1:0]=0b10`, and the `EIM_*` `BOOT_CFG` straps (`EIM_A18/20/21/23`, `EIM_RW`, `EIM_EB1`, `EIM_DA3/5/6/7`) point the ROM at uSDHC4. Full procedure: [`10-uart-console.md`](10-uart-console.md).
- **SYS/MPU PROG**: programming header for the U-COM Cortex-M3 (housekeeping MCU, not the application SoC).
- **SYS/JIG**: factory test jig connector.

**Located on the real hardware (2026-09-26):** the console leaves the MAIN board on `CN701`, crosses to the IO board's `CN4008`, and ends at **`CN4007` — the unlabelled 7-way flat-flex slot on the rear panel**, next to the `EXT` USB socket (1.0 mm pitch; pins RX/TX/GND plus a reset and a 3.3 V rail to leave alone). No disassembly needed. Pinout, cable and procedure: [`10-uart-console.md`](10-uart-console.md). Still unprobed: the live boot-log/U-Boot behaviour.

## Service manual references

All four primary technical documents are **preserved in [`manuals/`](manuals/)** for durability:

- [`manuals/sony-service-manual-hap-z1es.pdf`](manuals/sony-service-manual-hap-z1es.pdf) — 8.3 MB, full schematics, IC list (incl. the `IC101 = MCIMX6D5EYM10AC` part number we keep citing), PCB layout, audio path block diagram, DIAG sequence. Originally sourced from Elektrotanya 2026-05-26.
- [`manuals/sony-service-manual-hap-s1.pdf`](manuals/sony-service-manual-hap-s1.pdf) — 10.4 MB, same scope plus the integrated amplifier section (LM3876, NJW1194). Most board-level content overlaps with the HAP-Z1ES manual.
- [`manuals/sony-helpguide-hap-z1es.pdf`](manuals/sony-helpguide-hap-z1es.pdf) — 1.3 MB, end-user Help Guide. Live source: <https://helpguide.sony.net/ha/hapz1es/v1/en/print.pdf>.
- [`manuals/sony-helpguide-hap-s1.pdf`](manuals/sony-helpguide-hap-s1.pdf) — 1.4 MB, end-user Help Guide. Live source: <https://helpguide.sony.net/ha/haps1/v1/en/print.pdf>.

Live mirrors for the service manuals (in case you want to grab a fresh copy from upstream): [ManualsLib HAP-Z1ES](https://www.manualslib.com/manual/1606461/Sony-Hap-Z1es.html), [ManualsLib HAP-S1](https://www.manualslib.com/manual/893329/Sony-Hap-S1.html), [Elektrotanya HAP-Z1ES](https://elektrotanya.com/sony_hap-z1es.pdf/download.html), [Elektrotanya HAP-S1](https://elektrotanya.com/sony_hap-s1_ver.1.0_hdd_audio_player.pdf/download.html). Both anti-bot, manual browser download only.

Relevant pages:

- Block diagram: early pages of each manual.
- Board IDs and IC list: schematic section.
- Disassembly: dedicated section.
- DIAG mode entry: page 25 of the HAP-S1 manual (see [`05-diag-modes.md`](05-diag-modes.md) for the verified sequence).
