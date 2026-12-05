# Living room audio

A thrift-store surround setup for the apartment TV: a **Magnavox MFX 450** receiver ($10) and four vintage speakers ($40). Write-up: [dylanzickus.com/thrift-surround](https://dylanzickus.com/thrift-surround/).

No code yet. These are the working settings, so the setup can be rebuilt or automated later.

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
- Maxing the volume tripped the protection circuit once. A power cycle fixed it.

## Planned
- ESP32 inside the receiver: optocouplers across the front-panel buttons, plus encoder emulation for volume and source, exposed to Home Assistant. That avoids the IR codes I don't have.
- A Music Assistant player, probably via AirPlay to the TV.
- A center speaker and a powered sub.
