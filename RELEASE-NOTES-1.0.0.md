# Verse Quartermaster 1.0.0

The first release for Linux. Quartermaster is a desktop companion for Star Citizen: your fleet, where to
buy and sell, what to mine, what to craft, and a cockpit data screen for a small monitor beside the game.
It runs on your PC and opens in its own window. Nothing to sign up for.

Built and tested on Bazzite with KDE Plasma and the game running through the LUG Helper's Wine. Other
distros should work. On desktops other than KDE you place the data screen yourself the first time.

## What's in it

**My fleet.** Import your hangar from the Star Citizen Hangar Manager browser extension, or add ships by
hand. Each ship shows its role, size, cargo, insurance, pledge, what you paid and what it costs now.

**Ship sales.** Every ship you can buy or rent in game, by shop or by ship.

**Careers.** Trade routes for your ship and budget, where to sell your cargo, salvage runs, ship cargo
layout, UEX buy orders, mining by ore value, and refinery jobs with a notification when one is done.

**Items & crafting.** Find any item in shops, on the player market or in loot. Blueprints and the
missions that reward them. Wikelo's trades.

**Cockpit data screen.** Six pages for a 7" 1024x600 screen: flight, navigation, missions, combat,
mining and salvage. It's part of the app, so there's nothing extra to install.

**While the game runs.** With the game companion on, Quartermaster reads the game log and 5.0's
telemetry to fill in your location, contracts, ship, balance and cargo. Optional extras:
- reading scan signatures off the screen with Tesseract;
- Discord status;
- closing the data screen and itself when you quit the game.

## Installing

Download `verse-quartermaster.pyz` below. It's the whole app in one file. Put it somewhere it can stay and run
`python3 verse-quartermaster.pyz --install` to add it to your app menu.

## Needs

- Python 3.10 or newer and a Chromium-based browser (Chrome, Chromium, Edge or Brave; Flatpak ones work too).
- Tesseract and Pillow for scan reading and for adding refinery jobs from screenshots (optional).
- A free Strata key for where ores are found (optional).

Setup is in the README, and getting the game ready for telemetry is in GAME-SETUP.md.

## Not in this release

Windows. This release is Linux only.

Quartermaster is a fan-made community tool. It isn't affiliated with Cloud Imperium Games or Roberts
Space Industries.
