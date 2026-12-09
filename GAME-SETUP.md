# Setting up Star Citizen for Verse Quartermaster

Most of Verse Quartermaster works with nothing set up in the game. The parts that follow the game while
you play need two things: the game's **live game data** turned on (once), and the **switches** at the top
right of the app.

## 1. Turn on the game's live game data (telemetry)

Star Citizen 5.0 can share live data with programs on your own PC: the ship you're sitting in, your
aUEC balance, and your ship's warning lights. It's off until you turn it on in a settings file. It stays
on your PC: nothing is sent anywhere. (Some game versions have it on already; adding the line does no
harm either way.)

1. **Close Star Citizen** if it's running. The setting is only read when the game starts, and typing it
   in the in-game console does nothing.
2. **Open your game folder.** For the live servers it's usually
   `C:\Program Files\Roberts Space Industries\StarCitizen\LIVE`.
   Not sure where yours is? In the RSI Launcher, open *Settings → Games* and look at the library folder;
   the game is in its `StarCitizen\LIVE` folder. (Playing on the PTU? Use the `PTU` folder next to `LIVE`.)
3. **Open `user.cfg`** in that folder with Notepad. If there isn't one, make it: right-click in the
   folder → *New → Text Document*, and name it `user.cfg`. Check the name doesn't end up as
   `user.cfg.txt`: in File Explorer, tick *View → Show → File name extensions* to see the whole name.
   Windows may ask for permission, because the game is in Program Files: say yes.
4. **Add this line** on a line of its own, and save:

   ```
   server.game.telemetry.enabled = 1
   ```

   If the file already has other lines, leave them as they are.
5. **Start the game.** Verse Quartermaster finds the game's data by itself once you're in the verse.

**Check it worked:** sit in a ship's pilot seat and open Verse Quartermaster's *Ship loadout* tab: it
should pick the ship you're in. If it doesn't, check the line is spelled exactly as above, the file is
called `user.cfg` (not `user.cfg.txt`) and is in the same folder as the game's `Game.log`, and that you
restarted the game after saving.

**To turn it off again**, delete the line (or change the `1` to `0`) and restart the game.

The game updates (patches) don't remove `user.cfg`, but a full reinstall or a new channel folder does:
add the line again if the app stops following the game.

## 2. The switches in the app

At the top right of Verse Quartermaster:

| Switch | What it does | Needs |
| --- | --- | --- |
| **Game companion** | Follows the game while it runs: money and cargo for the *Trading* tab, your sessions, deaths and crimes. Off, the app doesn't read anything from the game. | The game's live data (step 1) for money and your ship |
| **Scan overlay** | A small box over the game showing your mining and salvage scans: the signature value and what it is (*Copper x3*, *Quantanium*), coloured by rarity. Drag it where you like; it never takes focus from the game. | *Game companion* on; the game in **Borderless** or **Windowed** mode |
| **Price check** | Hover the mouse over an item's name in game (your inventory, a shop, a loot box) and press **F8**: its UEX prices show in the overlay box for a few seconds — where it sells for the most, where it's cheapest to buy, and the player market. | *Game companion* on; the game in **Borderless** or **Windowed** mode |
| **SignalRGB** | Your SignalRGB lights go amber when you're targeted and red on a missile lock or when you're hit. | *Game companion* on, the game's live data (step 1), and SignalRGB running |

They're all off the first time you run the app; turn on the ones you want, and they stay as you left them.

### For the scan overlay and price check: Borderless mode

Nothing can sit on top of a game running in true fullscreen, so the overlay needs the game in
**Borderless** (or Windowed) mode: in Star Citizen, *Options → Graphics → Window Mode → Borderless*.
It looks and plays the same as fullscreen.

The overlay and price check read the scan numbers and item names off your screen with Windows' own text reader, so:

- the game must be the window in front (it pauses while you're alt-tabbed);
- price check reads the name the game shows by the pointer, so hover over the name itself (in a list)
  or the item (in your inventory, where its card opens beside it). If it picks a near name rather than
  the exact one, the card says *closest match*: check it's the right item. It can't price something with
  no name on screen, like an item lying on the floor;
- Windows needs a text-recognition language, which it has for most languages (English included). If the
  overlay always says *no scans yet* while you're scanning, add one in Windows: *Settings → Time &
  language → Language & region → your language → Language options → Optical character recognition*.

## 3. Your fleet: the Hangar Manager browser extension

The *My fleet* tab can import your ships from your RSI hangar with the free
[Star Citizen Hangar Manager](https://exrelax.github.io/star-citizen-hangar-manager/) extension (Edge,
Chrome or Brave):

1. Install the extension from that page.
2. Sign in on the RSI site and open [your hangar](https://robertsspaceindustries.com/en/account/pledges),
   then click the *Hangar Manager* button so it loads your hangar.
3. In Verse Quartermaster's *My fleet* tab, click *Import from Hangar Manager*. Tick *Auto-import* to
   keep it up to date by itself.

No extension? Use *Add ship…* to add your ships by hand.
