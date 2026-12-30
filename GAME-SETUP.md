# Setting up Star Citizen for Verse Quartermaster

Most of Verse Quartermaster works with nothing set up in the game. The parts that follow the game while
you play need the **Game companion** switch on, and for your ship, money and warning lights, the game's
**telemetry** turned on once.

These steps assume the game is installed with the [LUG Helper](https://github.com/starcitizen-lug/lug-helper)
in `~/Games/star-citizen`. If your Wine prefix is somewhere else, start the app with `VQ_WINEPREFIX` set
to it.

## 1. Turn on the game's telemetry

Star Citizen 5.0 can share live data with programs on your own PC: the ship you're sitting in, your aUEC
balance, your vitals and your ship's warning lights. It stays on your PC.

1. **In the game, open** *Options → Comms, FOIP, VR & Head Tracking* and scroll to the bottom.
2. **Set *Game Telemetry* to Yes.** Leave *Local Services Access* on *Local Only*, so only this PC can
   connect.
3. **Set *Game Telemetry Debug Info* to Yes** if you want the server's FPS and your ping on the data
   screen.

The game makes a passphrase there that programs have to send. Verse Quartermaster finds it in your game
profile by itself. *Game Telemetry Actions* lets programs press things for you. Only the data screen's CONTROLS
page needs it, so leave it off if you don't want that.

You can also turn it on in `user.cfg`, in the game's channel folder (the one with `Game.log` in it), with
the game closed:

```
server.game.telemetry.enabled = 1
server.game.telemetry.debug.displayinfo = 1
```

**Check it worked:** sit in a pilot seat and open *Careers → Trade routes*. It should pick the ship
you're in. The data screen's bottom bar stops saying *No telemetry*.

If it doesn't, check *Game Telemetry* is still on and restart the game. If you set your own passphrase
somewhere the app can't see, type it in with *Telemetry…* at the top right of the app. One typed in there
is used instead of the game's, so clear it if you make a new one in the game.

## 2. The switches in the app

At the top right of Verse Quartermaster:

| Switch | What it does | Needs |
| --- | --- | --- |
| **Game companion** | Follows the game while it runs: money and cargo for *Careers*, your sessions, deaths and crimes, and the data for the cockpit data screen. Off, the app reads nothing from the game. | Telemetry (step 1) for money and your ship |
| **Scan reading** | Reads the RS signature off each rock or wreck you ping and shows what it is (*Corundum x4*) on the data screen's MINING and SALVAGE pages. It only looks while one of those pages is open and the game is in front. | *Game companion* on, Tesseract and Pillow (see [Optional extras](README.md#optional-extras)), and the game in X11 mode (not HDR mode) |
| **Discord** | Your ship and where you are on your Discord profile while you play (*Playing 🚀 Drake Cutlass Black*, *Port Tressler · Stanton*). Anyone who can see your profile sees where you are. | *Game companion* on, and the Discord app running |

The switches are all off the first time you run the app and stay as you leave them.

## 3. The cockpit data screen

Plug in a small monitor (the screen is laid out for 1024x600) and click *Data screen* at the top of the
app. On KDE Plasma it goes full screen on the small monitor by itself.

To have the data screen open when the game starts, and everything close after you quit the game, add
these to the `"game"` section of `~/.config/sc-planner/config.json` while the app is stopped:

```
"open_datascreen": true, "close_with_game": true
```

With `close_with_game`, 15 seconds after the game exits Verse Quartermaster closes the data screen and
its own window, and stops. The wait
means a quick restart of the game doesn't close anything. Its window is closed through KDE Plasma. On
other desktops it stays open and says the app has stopped.

## 4. Your fleet: the Hangar Manager browser extension

*My fleet* imports your ships from your RSI hangar with the free
[Star Citizen Hangar Manager](https://exrelax.github.io/star-citizen-hangar-manager/) extension, in
Chrome, Chromium, Edge or Brave:

1. Install the extension from that page, or press *Get the extension* in *My fleet*.
2. Sign in on the RSI site, open [your hangar](https://robertsspaceindustries.com/en/account/pledges) and
   click the *Hangar Manager* button so it loads your hangar.
3. In *My fleet*, click *Import from Hangar Manager*. Tick *Auto-import* to keep it up to date.

The extension only reads RSI when you ask it to. After you buy or melt something, press *Open my RSI hangar*
and click *Hangar Manager* there. *My fleet* shows when your hangar was last updated.

No extension? *Add ship…* adds ships by hand.
