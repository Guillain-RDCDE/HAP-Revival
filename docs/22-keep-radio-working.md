# Keep internet radio working

The player still finds its stations through TuneIn's public API, in plain HTTP, and that part works.
What broke is the streams: most stations have moved to https, and the player's certificate store
and TLS stack, from 2019, can no longer open many of them
([why](18-community-findings.md#3-why-tunein-radio-broke-expired-root-certificates)).

[`hap_radio_proxy.py`](../tools/hap_radio_proxy.py) mends that from another machine on your
network. The only change on the player is the DNS server it uses.

## What it does, and what it doesn't

- It answers the player's lookups of `opml.radiotime.com` with the machine it runs on, and
  forwards every other lookup to a real resolver.
- It passes the player's TuneIn requests on to TuneIn unchanged, except the https stream addresses
  in a station's `Tune.ashx` answer, which it swaps for plain-http addresses on itself.
- It opens those https streams with a modern TLS stack and passes them on to the player, song
  titles included.
- It answers only the player (and any address given with `--allow`), and relays only stream
  addresses it handed out itself. Anyone else is refused, and named once in its output.

It does **not** bring back the radio entry in the player's own menu, or in Sony's app: since
30 November 2026 Sony's list of music services is empty
([details](18-community-findings.md#1-since-30-november-sonys-list-of-music-services-is-empty)).
Browse and play from a computer instead:

```bash
python tools/hap_client.py <hap-ip> radio-browse root
python tools/hap_client.py <hap-ip> play-station --uri <uri>
```

The player's radio plays MP3, and AAC up to 48 kHz and 576 kbps, but not FLAC
([which streams](18-community-findings.md#2-which-streams-the-radio-player-accepts)).

## What you need

- A machine that stays on, on the same network as the player: a Raspberry Pi, a NAS or a PC, with
  Python 3.10 or later and nothing else.
- Ports udp/53 and tcp/80 free on it, and open in its firewall. On Linux, ports below 1024 need
  root (`sudo`). On Windows, allow Python on private networks when the firewall asks. A Synology
  NAS already uses port 80 for DSM: run the proxy in a container with its own address on your
  network (a Docker *macvlan* network).
- A way to give the player a different DNS server: your router's DHCP reservation for the player,
  if it has a DNS field, or the player's own network settings.

## Set it up

1. Start the proxy on that machine, with the player's address:

   ```bash
   python tools/hap_radio_proxy.py <hap-ip>
   ```

   It names the player it found and the address it listens on. Keep it running.

2. Give the player that address as its DNS server, in one of two places:

   - **On your router**, if its DHCP reservation for the player has a DNS server field (some
     routers show one next to the reserved address). Only the player is affected, and it keeps its
     automatic network settings.
   - **On the player**, if your router has no such field: *Settings → Network Settings → Internet
     Settings → Wired Setup → Custom → Specify IP Address*, as the HAP-S1's manual describes it
     (*Wireless Setup* offers the same choice). Enter the address, subnet mask and default gateway
     the player has now (*Settings → Network Settings → View Network Status* shows them), and the
     proxy's address as the primary DNS. Then make sure that address stays the player's: reserve
     it on the router, or pick one outside the router's DHCP range.

3. Make the player fetch its network settings again: unplug its power for a few seconds or, if it
   is wired, its network cable. The power button is not enough, because in standby the player
   stays on the network. The proxy says *The player at … is now using this proxy.* when the player
   first looks TuneIn up.

4. Play a station whose stream is https. The proxy names the station and says how many of its
   streams it relayed.

Each time it starts, the proxy also asks the player to browse TuneIn's top level, which only reads,
and says whether that request came through it. A player pointed at the proxy only moments ago may
still remember TuneIn's real address for a few minutes. It shows up as soon as it asks again.

Tested on a HAP-S1 (`0019404R`) on 1 December 2026: three https stations, in AAC and MP3, played
through the relay with their song titles, and a plain-http station played directly.

## Undo it

- **Router:** clear the DNS field, then unplug the player's power for a few seconds or, if it is
  wired, its network cable.
- **Player:** set *Internet Settings → Wired Setup* back to automatic.

Then stop the proxy with Ctrl-C. Nothing else on the player was changed.

While the player uses the proxy, it depends on it for every lookup. If the proxy's machine is off,
the player's network services stop until the proxy runs again or the setting is undone.

## What goes where

- The player's other lookups go to the resolver given with `--upstream`, `1.1.1.1` by default.
  Your router's address works too.
- TuneIn's own address is looked up at that resolver as well, never through the proxy machine's own
  resolver, so the proxy can't loop back on itself.
- TuneIn requests go to TuneIn as before, with the player's own parameters.
- The https streams are opened by the proxy's machine.
- Nothing is written to disk. The proxy prints what it does, in your language; debugging details
  go to stderr, in English.
