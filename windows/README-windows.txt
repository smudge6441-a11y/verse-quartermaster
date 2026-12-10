Verse Quartermaster 2.3.0 (Windows)
====================================
By Valkyrie_41

Your fleet, CCU planning, ship loadouts, ways to make money, items,
crafting and Wikelo's trades in one app:

  Ship loadout
    - Pick a ship and swap its guns, missiles and components; see DPS,
      shields, power, cooling and signature against stock, and a shopping list
  Make money
    - Trade routes, sell my cargo, missions, salvage, hauling, buy orders,
      mining and refinery jobs
  Items & crafting
    - Item finder: every way to get any item (shops, player market, loot,
      crafting)
    - Crafting: the patch's blueprints and the missions that reward them
    - Wikelo: Wikelo's trades, what each gives and what to bring
  Ship sales
    - Every ship for sale or rent in game, by shop or by ship, with prices

Run VerseQuartermaster.exe. No install needed. For a desktop shortcut,
right-click Create-Shortcut.ps1 -> Run with PowerShell.

The app opens in a window of its own (a Microsoft Edge or Chrome app
window, or your default browser). It runs a small server on this PC only
(127.0.0.1), so nothing on the internet can reach it. Closing the window
leaves it running for sale alerts; click Quit at the top right to stop it.

While you play
--------------
The switches at the top right turn on the parts that follow the game:
  Game companion - money, cargo and your sessions while the game runs
  Scan overlay   - your mining and salvage scans in a small box over the
                   game (play in Borderless mode)
  Price check    - hover an item's name in game and press F8 to see its
                   UEX prices in the overlay box
  SignalRGB      - your lights go amber when targeted, red when locked or hit
They need the game's live data turned on once: add this line to user.cfg
in your game folder (e.g. ...\StarCitizen\LIVE\user.cfg) and restart:
  server.game.telemetry.enabled = 1
Step by step: https://github.com/smudge6441-a11y/verse-quartermaster/blob/main/GAME-SETUP.md

Data and settings are kept in %LOCALAPPDATA%\sc-trade, %LOCALAPPDATA%\sc-loadout and
%LOCALAPPDATA%\sc-planner.

Data: UEX and SC Trade Tools (prices, stations, ships, player market) and
the Star Citizen Wiki API (ship and item stats, blueprints, missions and
lootable items) and Loot Verse (where loot spawns). Prices are
player-reported, so check the terminal or shop before you buy.

Signing
-------
If this zip has Install-Certificate.bat in it, the exe is signed with a
self-signed certificate (SHA-1 59B37296E547363FD903FD23CE969B5E0CDC76F7).
Double-click Install-Certificate.bat to trust the publisher for your Windows
user, or, the first time Windows shows "Windows protected your PC", click
"More info" -> "Run anyway".

Without Install-Certificate.bat the exe is unsigned: Windows warns the same
way the first time ("More info" -> "Run anyway").

This is a community tool. It isn't affiliated with Cloud Imperium Games or RSI.
