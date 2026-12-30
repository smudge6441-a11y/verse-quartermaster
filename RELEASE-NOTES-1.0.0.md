# Verse Quartermaster 1.0.0

The first public release. Quartermaster is a companion for Star Citizen on Linux: your fleet, where to buy and sell, what to
mine, what to craft, and a cockpit data screen for a small monitor beside the game. It runs on your PC and opens in its own
window. Nothing to sign up for.

Built and tested on CachyOS and Bazzite with KDE Plasma, and the game installed with the LUG Helper. Other distros should work. On desktops
other than KDE you place the data screen yourself the first time.

## What's in it

**My fleet.** Import your hangar from the Star Citizen Hangar Manager browser extension, or add ships by hand. Each ship shows
its role, size, cargo, insurance, pledge, what you paid and what it costs now.

**Ship sales.** Every ship you can buy or rent in game, by shop or by ship.

**Careers.** Trade routes for your ship and budget, where to sell your cargo, salvage runs, ship cargo layout, UEX buy orders,
mining by ore value, and refinery jobs with a notification when one is done.

**Items & crafting.** Find any item in shops, on the player market or in loot. Blueprints and the missions that reward them.
Wikelo's trades.

**Cockpit data screen.** Thirteen pages for a 7" 1024x600 screen, and it scales to other sizes: flight with a hologram of your
ship, a landing guide, a map, missions, combat, mining, salvage, hauling, ship buttons, your suit and armour, blueprints, a
logbook, Executive Hangar times and a page you make yourself. Swipe, tap or use the arrow keys to change page.

**While the game runs.** With the game companion on, Quartermaster reads the game's log and its telemetry to fill in your
location, contracts, ship, balance and cargo. It can also show your ship on Discord, and close itself when you quit the game.

## Installing

Download `verse-quartermaster.pyz` below. It's the whole app in one file. Put it somewhere it can stay and run
`python3 verse-quartermaster.pyz --install` to add it to your app menu.

## Needs

- Python 3.10 or newer, and Chrome, Chromium, Edge or Brave (Flatpak ones work too).
- Optional: Pillow, numpy and DracoPy for the ship holograms, and Tesseract for reading scans and screenshots.
- Optional: a free Strata key for where ores are found.

Setup is in the README, and getting the game ready is in GAME-SETUP.md.

## Good to know

- Your armour on the SUIT page is drawn from the game files on your own PC. They're only read, never changed, but the game's
  licence says not to take it apart, so it's your call. The README says how to turn that off.
- It's Linux only.

Quartermaster is a fan-made community tool. It isn't affiliated with Cloud Imperium Games or Roberts Space Industries.
