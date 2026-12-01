# Phone controllers for the couch box

Lets any phone on the apartment Wi-Fi act as a gamepad on the couch box (Bazzite KDE, ES-DE front end). Write-up: [dylanzickus.com/couch-box](https://dylanzickus.com/couch-box/).

| Phone | App | Server on the box |
|---|---|---|
| iPhone | VGamepad | `VGamepad.Server` from the VGamepad Linux AppImage, run as a user service (`systemd/vgamepad.service`), TCP 5321 |
| Android | [VirtualGamePad Mobile](https://f-droid.org/en/packages/io.github.kitswas.virtualgamepadmobile) (F-Droid) | [VirtualGamePad-PC](https://github.com/kitswas/VirtualGamePad-PC) Linux build, one instance per player, TCP 7001-7004 |

## Android: headless, auto-scaling slots

The VirtualGamePad server is a Qt desktop app: a window with a "start server" button, one virtual gamepad (uinput) per instance, and a random port unless `port=` is set in `VirtualGamePad.ini`. To make it invisible and multi-player:

- **`couch-pad-start N`** runs slot *N* on port `7001+N` (last digit = player number). Each slot gets a hard-linked copy of the app with its own `VirtualGamePad.ini`, and is launched inside its own **headless gamescope** so nothing shows on the TV. `xdotool` clicks the start button (at 521,145 in the 800x600 window) and the script waits for the port to open.
- **`couch-pad@.service`**: systemd user template, one unit per slot.
- **`couch-pad-scale`** (+ `couch-pad-scale.service`, enabled at login): always keeps one free slot. When someone connects to the highest running slot it starts the next one (max 4). If the top two slots sit empty for 2 minutes, the top one is stopped. Slot 0 always runs.

Phones remember their port after the first connect. Set the app's polling interval as low as it goes (20 ms); at the default 80 ms, quick taps get dropped.

## Install

```bash
# server: unzip Virtual-GamePad-Ubuntu.zip into ~/Applications/vgp-android, set port/executor once via the GUI
install -m755 couch-pad-start couch-pad-scale ~/.local/bin/
cp systemd/couch-pad@.service systemd/couch-pad-scale.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now couch-pad-scale
```

The box's firewall drops LAN traffic by default, so the pad ports get a LAN-only exception:

```bash
sudo firewall-cmd --permanent --zone=FedoraWorkstation --add-rich-rule='rule priority="-20" family="ipv4" source address="<lan-subnet>" port port="7001-7004" protocol="tcp" accept'
sudo firewall-cmd --reload
```

`autostart/no-notifications.desktop` (in `~/.config/autostart/`) keeps KDE notification popups off the TV.

## Notes

- If the slots restart while a game is open, relaunch the game so it picks up the new virtual pads.
- VGamepad's Android app crashed on launch on a Galaxy S23+, which is why Android uses VirtualGamePad instead.
