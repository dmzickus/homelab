# Living room audio

A thrift-store surround setup for the apartment TV: a **Magnavox MFX 450** receiver ($10) and four vintage speakers ($40). Write-up: [dylanzickus.com/thrift-surround](https://dylanzickus.com/thrift-surround/).

These are the working settings, so the setup can be rebuilt. The receiver's control firmware (ESP32 + ESPHome) lives in [embedded-projects/smart-home/mfx450_remote](https://github.com/dmzickus/embedded-projects/tree/main/smart-home/mfx450_remote).

## Hardware
| Part | Notes |
|---|---|
| Magnavox MFX 450 | c. 2000 5.1 receiver, Dolby Digital + DTS, optical and coax in, no HDMI, no remote |
| EMI 629 (pair) | Fronts. 8 Ω, late-'60s/'70s British, "Brilliance" treble switch set to Normal |
| Nordmende SP-600 (pair) | Rears. 8 Ω, 30 W max, less efficient than the EMIs |
| 18/2 wire, 100 ft | Plenty for apartment runs |
| Toslink cable | TV optical out → receiver optical in |

## Receiver settings
| Setting | Value |
|---|---|
| Speakers | Front: Large · Center: No · Surround: Yes · Sub: No (4.0) |
| Distance | Front 9 ft · Rear 5.5 ft |
| Levels | Fronts cut, rears boosted (Nordmendes need it). Calibrated with a phone SPL meter |
| Digital input | Optical → TV source |
| Loudness | Off |
| Bluetooth-to-RCA adapter | CD input |

## TV (TCL Roku TV)
- Audio output: **Optical**
- Digital format: **Dolby D**. Auto/DD+ crackles and drops out, because the receiver predates Dolby Digital Plus.
- With Dolby Digital the TV's volume is fixed, so volume lives on the receiver.

## Behaviour worth knowing
- Dolby Digital 5.1 shows as `AC3 3/2.1` and gives real separate rears.
- Surround **off** downmixes everything to the fronts, 5.1 included (display shows `DOWNMIX`).
- Pro Logic, Hall and the Virtual modes add delay and reverb to the rears. There's no all-channel stereo mode.
- The volume encoder is dirty. Contact cleaner helped, and it needs another round.
- The protection circuit trips above about volume 40. A power cycle fixes it. The ESP caps the volume at 35.

## Home Assistant control (Dec 2026)
- An ESP32 inside the receiver injects RC-5 remote codes straight into the IR receiver's output line (no IR LED). HA gets power, TV/CD source, mute and an absolute 0-50 volume. Details and code: [mfx450_remote](https://github.com/dmzickus/embedded-projects/tree/main/smart-home/mfx450_remote).
- Quirks: source/power keys must be held ~0.5 s; fast separate volume taps get dropped (a real remote too), but its hold auto-repeat is exact (`steps = frames - 4`), so each volume change is one hold.
- The receiver doesn't report its volume. The ESP tracks it and resyncs (hold to 0, back up) whenever it wakes the receiver.

## Music Assistant
- Player: **Living Room Speakers** = AirPlay to the Roku TV (TV AirPlay set to "Use password", saved in the MA player settings). The TV's optical out is fixed level, so AirPlay volume does nothing on its own.
- MA HA plugin exposes the receiver's Power switch and Volume Percent (0-100, a percentage of the ESP's Max Volume of 35). On the player: Power control → Power switch, Volume control → Volume Percent, Mute → fake, and "ignore volume" on the AirPlay protocol so the TV's reports don't overwrite the receiver.
- Spotify Connect plugin enabled for this player, with volume mode **Sync Spotify app volume** so the Spotify slider drives the receiver.
- Starting the player wakes the receiver on TV; standby when the player is turned off; the MA volume slider moves the receiver.
- Announce volume strategy: **Do not adjust volume** (each volume change is a slow IR hold).
- Tested end to end (Dec 2026) with Spotify from standby: playing after ~4 s, at the set volume after ~11 s (the resync acts as a fade-in). The TV's own speakers stay silent with optical out, so no mute automation is needed.

## Home Assistant automations
- **Living Room Echo Spotify to Speakers:** when the living room Echo starts Spotify, turn the speakers on if needed and transfer playback to the MA Spotify Connect device. If the transfer doesn't take, pause the Echo and play the track through MA with radio mode.
- **Living Room Speakers mute pauses music:** a mute call while music plays pauses it and undoes the volume-0 mute; unmute while paused resumes.
- **Living Room receiver idle off:** after 15 min with the receiver on, nothing playing, the TV off and the source on TV, turn the player off (receiver to standby).

## Alexa
- **Living Room Speakers** is exposed (on/off, volume, play/pause, mute). The receiver's own switch and volume entities are not.
- "Alexa, play X" on the living room Echo starts on the Echo, then moves to the speakers a few seconds later.

## Known limitation
- Front-panel or Flipper use isn't seen by the ESP, so HA's power/volume state is stale until the next command or resync.

## Still to do
- A center speaker and a powered sub.
- An Alexa skill that plays straight to the speakers, skipping the Echo.
