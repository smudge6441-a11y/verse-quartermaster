# Verse Quartermaster

Fan-made, free and unofficial: it isn't affiliated with Cloud Imperium Games.

A Star Citizen companion for Linux. It keeps your fleet, finds ships to buy or rent, plans trade runs and
other careers, tracks down items and blueprints, and puts a cockpit data screen on a small second monitor
while you fly.

It reads public community data (UEX, SC Trade Tools, the Star Citizen Wiki, Loot Verse and Strata) and,
while you play, the game's own log and live telemetry on your PC. It never changes the game.

![Trade routes for a C2 Hercules, best profit first](docs/screenshots/trade-routes.png)

![The cockpit data screen's FLIGHT page](docs/screenshots/data-screen-flight.png)

## Getting started

You need Python 3.10 or newer, which most distros already have, and a Chromium-based browser (Chrome,
Chromium, Edge or Brave; the Flatpak versions work too).

The app is one file. Download `verse-quartermaster.pyz` from the
[releases page](https://github.com/smudge6441-a11y/verse-quartermaster/releases), put it somewhere it can
stay, and add it to your app menu:

```
python3 verse-quartermaster.pyz --install
```

Then start it from the menu, or with `python3 verse-quartermaster.pyz`. To update, replace the file with the
new one. `--uninstall` takes it out of the menu and leaves your settings alone.

The app runs a small web server on your PC (127.0.0.1 only, so nothing outside your PC can reach it) and
opens its page in an app window of your browser, with no tabs or address bar. Closing the window leaves
it running, so refinery alerts and the game-following parts carry on. *Quit* at the top right stops it.
Running it again while it's running just opens the window.

It expects Star Citizen where the [LUG Helper](https://github.com/starcitizen-lug/lug-helper) puts it,
`~/Games/star-citizen`. If yours is somewhere else, set `VQ_WINEPREFIX` to your Wine prefix.

### Optional extras

Everything above works without these.

- **Tesseract and Pillow** read text off the screen: mining and salvage scans, commodity terminals, and
  refinery jobs from screenshots.
- **Pillow, numpy and DracoPy** draw your ship on the data screen. Without them you get a plain outline.

First install your distro's packages:

**Arch, CachyOS**

```
sudo pacman -S --needed tesseract tesseract-data-eng python-pillow python-numpy
```

**Bazzite**

```
brew install tesseract
pip install --user pillow numpy
```

**Fedora**

```
sudo dnf install tesseract python3-pillow python3-numpy
```

**Ubuntu, Debian**

```
sudo apt install tesseract-ocr python3-pil python3-numpy
```

Then let Quartermaster fetch the rest. This is the same on every distro:

```
python3 verse-quartermaster.pyz --setup
```

It downloads two things to `~/.local/share/sc-planner/parts`, checks them, and tells you if anything is still missing:

- **DracoPy**, from PyPI, in the build for your version of Python. After a Python update the app fetches the new one
  by itself.
- **Tesseract's small English file**, which the screen reading is tested with. Arch and CachyOS install a bigger one
  that is slower and can't read refinery work orders. Your system's own file isn't touched.

If Verse Quartermaster is running, quit it and start it again afterwards.

To have it follow the game while you play, see [Setting up Star Citizen](GAME-SETUP.md).

## Tabs

### My fleet
The ships you own. Import them from your RSI hangar with the
[Star Citizen Hangar Manager](https://exrelax.github.io/star-citizen-hangar-manager/) browser extension
(by exrelax, MIT licence): open your hangar on the RSI site, let the extension load it, then click
*Import from Hangar Manager*. The app reads the extension's storage on your PC, with the browser open or
closed. Tick *Auto-import* and every newer save is picked up by itself. *Add ship…* adds one by hand.

*Hangar* shows each ship as a card with its picture in colour, or a grey hologram where Fleetyards has no
coloured one. The pictures are CIG's ships, downloaded from Fleetyards to your PC and not part of this repo.
To use your own logo, table background or hangar backdrop, put `logo`, `hull` or `hangar` (.svg, .png, .webp
or .jpg) in `~/.local/share/sc-planner/art`.

*Ship list* is the same fleet as a table. Each ship shows its role, size, cargo, crew,
insurance, the pledge it came in, what you paid, whether it's flyable this patch, and its price in the
pledge store and in game. Group by role, maker, size,
pledge or source. Ships the import can't match show in amber; edit one to pick the right ship.

*Plan* is for the ships you want next. For each one, choose to buy it in game, buy it with store credit, upgrade a
ship you own or melt one. You see what each step costs, how much credit and aUEC you'd have left, and whether RSI is
selling the ship or an upgrade to it now. It also shows when the next buy-back tokens come. It's only a planner, so it
can't buy, melt or upgrade anything.

![The ship list](docs/screenshots/fleet.png)

*Modules & add-ons* lists modules and add-ons in your hangar. One for a ship you no longer have is amber.

### Ship sales
Every ship you can buy (*For sale*) or rent (*Rentals*, per day) in game, grouped by shop or by ship,
with the price and how old it is.

### Careers
One row of pages for making aUEC. A summary line compares your best trade run, salvage and hauling per
hour, and the best ore to mine.

- **Trade routes**: your ship, budget and where you are, and it shows what to buy, where to sell and the
  profit. Filter by loading type, system, illegal or volatile goods and price age. *Then carry* shows the
  best trip out of where you sell, so you don't fly back empty. *Fly this run* shows the run and its next
  stop on the data screen. *Go easy on old stock* plans on less of a reported stock the older the report
  is, and *I'm at* can follow you around with *Where I am now*.
- **Sell my cargo**: every place that buys what you're carrying, best total first. With telemetry on,
  *Holding* lists the cargo you've bought in game and not sold yet, and *Your trades vs UEX* checks UEX's
  prices against what the game actually charged you.
- **Salvage**: every RMC and construction material buyer, with aUEC per run and per hour for your ship.
- **Ship cargo layout**: add a contract's crates or a commodity's SCU and see them packed into your
  ship's cargo grid, layer by layer, with what to set *max crate* to at the terminal.
- **UEX buy orders**: what players on the UEX marketplace want to buy and what they pay. Pick a post to
  see where to loot or buy the item, then jump to it in the Item finder or Crafting. Agree the trade
  with the buyer on UEX before you go.
- **Mining**: every ore by what a SCU sells for, the best buyer and refinery, and the best places to find
  it. Where ores are found comes from [Strata](https://strata.celd.space/orefinder), which needs a free
  key of your own (*Strata key…*). *Precision jump…* tells you where to cut quantum travel to drop into a
  chosen band of Stanton's Aaron Halo.
- **Refinery jobs**: your jobs at refineries with time left and what they're worth. You get a desktop
  notification when one is ready. Take a screenshot of the work order at the terminal and the job is added
  for you (needs Tesseract and Pillow). The job's cost is filled in from your balance if you made one payment in
  the three minutes before. If a job was missed, *Read screenshots again* goes through the last three days'
  screenshots.

### Items & crafting
- **Item finder**: search any item and see every way to get it: shops with prices, the player market,
  where it can be looted (with the odds), and whether it can be crafted.
- **Crafting**: the patch's blueprints, what each needs, and every mission that can reward it with the
  chance per completion. Owned blueprints come from your game logs.
- **Wikelo**: Wikelo's trades, what each one asks for and where to get it.

![The item finder](docs/screenshots/item-finder.png)

## Cockpit data screen

A full-screen page for a small monitor beside the game, built for a 7" 1024x600 screen. Open it with
*Data screen* at the top of the app, from the menu entry's *Data screen* action, or with
`python3 verse-quartermaster.pyz --screen`. It can also open by itself when the game starts.

It has seven pages. Change page with the left and right arrow keys, or tap the left or right of the screen.
Keys 1 to 7 go straight to a page:

| Page | Shows |
| --- | --- |
| FLIGHT | Your ship: shields, hull, fuel, speed, weapons and every system's warning light. On foot it shows your health, vitals and surroundings. The bottom bar has the server you're on |
| NAV | Where you are, your quantum route, the zone (armistice, monitored space, jurisdiction) and recent events |
| MISSIONS | The contract you're tracking (objective, who it's from, progress, time left), active contracts and what you've finished this session |
| COMBAT | Kills, ships destroyed near you and by whom, and your legal status. In a ship, its shields and hull and what this fight has cost it |
| MINING | The RS signatures you scan, named (*Corundum x4*) with what each sells for, your refinery jobs and what you've scanned this session |
| SALVAGE | The claim you're working, wreck scans, RMC and CMAT prices, your ship and claims done |
| HAULING | All your hauling contracts: the next stop, then the rest in the order to fly them, with what to load and drop at each. It shows what's aboard, what was lost with the ship and whether it all fits. Stops that two contracts share are marked, and so are ones a Hull C can't load at. What you've earned today is kept if you restart the game |

It opens full screen on a 1024x600 monitor, or the smallest of several. On KDE Plasma a KWin script does
this. On other desktops, move it there yourself the first time.

Scan signatures are read off the game's screen. The game doesn't log them or send them in telemetry,
so this is the only way to get them. Turn on **Scan reading** at the top of the app. It only looks while the
MINING or SALVAGE page is open and the game is the window in front. It needs
[Tesseract](https://github.com/tesseract-ocr/tesseract), Pillow and the game in Wine's usual X11 mode. In Wine's Wayland mode (used for HDR) there's no window it can read.

`--screen NAV` (or any page, or `NEXT`) switches page. To change page while the game is in front, set a
keyboard shortcut in your desktop's settings that runs `python3 /path/to/verse-quartermaster.pyz --screen NEXT`.
`--screen QUIT` closes it.

Ship holograms come from [FleetYards](https://fleetyards.net) models and need the optional extras above.

## Reading commodity terminals

Quartermaster can read a terminal's prices and stock off a screenshot. Your trade routes then use what you saw
over older reports, and you can send it to UEX for everyone else.

Set a keyboard shortcut in your desktop's settings that runs:

```
python3 /path/to/verse-quartermaster.pyz --terminal
```

Press it at a terminal on the *Buy* list, then on *Local Market Value*, scrolling down to get the rest. A
notification says how many prices it read. The station is filled in for you when telemetry is on.

It needs Tesseract and Pillow, and one of these to take the picture: `spectacle` (KDE), `grim` (Sway,
Hyprland), `gnome-screenshot`, `xfce4-screenshooter` or `scrot`. If your desktop has none of them, save a
screenshot to `~/Pictures/Screenshots/UEX` yourself and it's read when you open **UEX…**. So far it's been used
with KDE's Spectacle on a 5120x1440 screen, at Stanton's blue terminals and Pyro's orange ones. If it misses
things on yours, open an issue with the picture.

**UEX…** at the top of the app shows what it read beside the picture. Lines it isn't sure of are marked. Correct or
untick what you like, then press *Send*. Nothing is sent before that. You need a UEX account that's a Datarunner's,
your secret key from your UEX profile, and an access token from UEX's My Apps page. The keys stay on your PC in a file only
you can read. Only the shop's list is sent, without your balance or your cargo.

*Buy* and *Sell* are from your side, as on UEX: goods on *Local Market Value* are ones the shop buys from you.

## While the game runs

Turn on **Game companion** at the top right and the app follows the game while it runs. Off, it reads
nothing from the game. What it does:

- Reads `Game.log` for your location, contracts, kills, deaths, crimes and sales, this session and for
  the whole patch.
- With Star Citizen 5.0's telemetry on: picks the ship you're sitting in on the Trade routes and Salvage pages,
  keeps your budget at your aUEC balance, and records the cargo you buy and sell.
- **Scan reading**: the RS signatures of the rocks and wrecks you ping, for the data screen.
- **Discord**: your ship and where you are on your Discord profile while you play.
- When you quit the game it can close the data screen and itself (`close_with_game`).

Setting the game up for this: [GAME-SETUP.md](GAME-SETUP.md).

## Data

| Source | Used for |
| --- | --- |
| [UEX](https://uexcorp.space) | Commodity, item and ship prices, stations, rentals, the player marketplace |
| [SC Trade Tools](https://sc-trade.tools) | Newer commodity price reports |
| [Star Citizen Wiki](https://starcitizen.tools) and its [API](https://api.star-citizen.wiki) | Ship and item stats, cargo grids, blueprints, missions, Wikelo's trades |
| [Loot Verse](https://loot-verse.com) | Where loot spawns, and the odds |
| [Strata](https://strata.celd.space/orefinder) (celd.space) | Where each ore is found. Needs your own free API key; non-commercial use only |
| Jordessey via [VerseBase](https://verse-base.com/precision-jump.html), and [cstone.space](https://cstone.space) | Precision jump positions and the Aaron Halo's bands |
| [FleetYards](https://fleetyards.net) | Ship models for the data screen's holograms |
| [Hangar Manager](https://exrelax.github.io/star-citizen-hangar-manager/) | Your pledges, read from the extension on your PC |

Prices are player-reported, so check the terminal before you buy.

Settings and your fleet are in `~/.config/sc-planner`. Downloaded data is cached in `~/.cache`, and
the game companion's files are in `~/.local/share/sc-planner/game`.

## For developers

The app is plain Python with the standard library and a page in `src/web/`:

- `server.py` serves the page and answers its calls; `quartermaster.py` starts it and opens the window.
- `web_fleet.py`, `web_items.py`, `web_apps.py`, `web_money.py` and `web_wikelo.py` hold one view per
  tab, which turns the tab's settings into JSON for the page.
- The data and the sums live in modules like `fleet.py`, `ships.py`, `money.py`, `tradedata.py`,
  `itemfinder.py` and `crafting.py`.
- `game_companion.py`, `gamelog.py` and `game_live.py` follow the game; `sc_telemetry.py` reads its
  telemetry.
- `screen.py` works out the data screen's pages and `screen_window.py` opens its window.
  `scan_reader.py` reads scan signatures off the game's window (libX11 and Tesseract).

To run it from the source, or build the one-file app (it ends up in `dist/`):

```
git clone https://github.com/smudge6441-a11y/verse-quartermaster.git
cd verse-quartermaster
python3 src/quartermaster.py
python3 packaging/build.py
```

The tests run the app on made-up data, offline, with its settings in a throwaway folder:

```
python3 tests/run_fake.py 47900            # the app on made-up data, at http://127.0.0.1:47900/
python3 tests/test_api.py 47900            # every tab's actions
python3 tests/test_page.py 47900 shots/    # clicks through the page in Chromium (needs Playwright)
python3 tests/test_screen.py 47900 shots/  # the data screen's pages (needs Playwright)
python3 tests/test_scan_reader.py         # the scan reader keeping markers apart, and its voting
python3 tests/test_screen_window.py       # finding the data screen's browser, so it closes with the game
python3 tests/test_actions.py             # every button has an action behind it
python3 tests/test_parts.py               # what --setup fetches and keeps
```

Set `VQ_SCREEN_REPLAY` to one of `tests/screen/*.jsonl` before `run_fake.py` to give the data screen
some telemetry.

## Licence

Copyright © 2026 the author of Verse Quartermaster. GPL v3, see [LICENSE](LICENSE). Fonts in `src/web/fonts` are under the SIL
Open Font License.

Community tool, not affiliated with Cloud Imperium Games or Roberts Space Industries. Star Citizen is a
trademark of Cloud Imperium Rights LLC.
