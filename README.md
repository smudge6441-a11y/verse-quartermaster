# Verse Quartermaster

By **Valkyrie_41**.

A Star Citizen companion app for Windows: your fleet, a CCU planner, ship sales and rentals, ways to
make money (trade routes, missions, salvage, hauling, mining), and an item finder with crafting
blueprints. It reads public community data (UEX, SC Trade Tools, the Star Citizen Wiki, Loot Verse and
Strata); it never touches the game.

**[Download the latest release](https://github.com/smudge6441-a11y/verse-quartermaster/releases/latest)**:
unzip and run `VerseQuartermaster.exe`, no install needed. To have it follow the game while you play
(money, cargo, scans over the game, lights), see **[Setting up Star Citizen](GAME-SETUP.md)**. For a desktop shortcut, right-click
`Create-Shortcut.ps1` → *Run with PowerShell*.

The app is a web page in a window of its own: the exe runs a small server on your PC (127.0.0.1 only,
nothing is reachable from outside it) and shows the page in an app window of Microsoft Edge, or Chrome
(no tabs or address bar), or in your default browser if neither is there. Closing the window leaves it
running, so sale alerts and the parts that follow the game carry on: *Quit* at the top right stops it.
Running it again while it's running just opens the window again. Your fleet, settings and caches are
where 1.x kept them, so nothing needs moving.

## Tabs

### My fleet
The ships you own, from your RSI hangar as the
[Star Citizen Hangar Manager](https://exrelax.github.io/star-citizen-hangar-manager/) browser extension
(by exrelax, MIT licence) saves it. Install the extension in Edge, Chrome or Brave, open
[your RSI hangar](https://robertsspaceindustries.com/en/account/pledges) while signed in and click
*Hangar Manager* so it loads your hangar and buy-back; then *Import from Hangar Manager* reads them
from the browser's storage on this PC (read only, with the browser open or closed). With
*Auto-import* ticked, each time the extension saves a newer hangar it's imported by itself, even one
saved while the app was closed. *Add ship…* adds one by hand, for ships bought in game or gifted.

Each ship shows its role, size, cargo and crew, insurance (the best one its pledge has), the pledge it
came in and what you paid, whether it's flyable this patch (a concept shows its loaners) and its price
in the pledge store and in game. Group by role, maker, size, pledge or where you got it, or tick
*Flyable only*. A new import replaces the ships from the last one and keeps the ones you added by hand;
ships it can't match to UEX's list show in amber (edit one to pick the ship).

*Modules & add-ons* lists the ship modules and add-ons in your hangar: ones bought on their own
("Add-Ons - Galaxy - Med Bay Module", upgrade kits) with what they cost, and modules that came in a
pack (the Industrial Pack's Apollo modules), which have no price of their own. One for a ship that's
no longer in your fleet (upgraded or melted) is amber.

*Buy-back & CCUs* lists what the import found besides ships: CCUs still in your hangar and everything
in buy-back, with the upgrade's from and to ships, value and date. The store version of Hangar Manager
doesn't record what buying a pledge back costs, so those show no value: the CCU planner then counts a
buy-back CCU at its store price and leaves buy-back ships out. A build of the extension that reads
buy-back prices (each pledge's buy-back page, and RSI's upgrade prices for CCUs) fills them in.

The extension has no export of its own yet, so this reads how it stores its data (version 3 of its
hangar). If an update to the extension changes that, the import says it can't read it.

Your fleet is kept in `fleet.json` in `%LOCALAPPDATA%\sc-planner` (on Linux, `~/.config/sc-planner`).

### CCU planner
A list of the ships (and packs) you want to work towards. Type one into *Add a target* to add it;
▲ ▼ reorder the list and *Remove* takes one off. The list is kept in the app's settings
(`%LOCALAPPDATA%\sc-planner\config.json`) between runs.

Each target shows what RSI's pledge store has on sale now (its price, and its warbond price when a
warbond is on sale), the cheapest way to it from what you have, each step with its cost, and up to
four other ways underneath. The *Running total* adds up the targets from the top, and the last row
gives what's still to spend on all of them, how much of it is new money (warbonds always are) and
the credit or melts that pay for the rest. Each target is planned on its own, so two of them may
upgrade the same ship of yours or use the same CCU: check the steps before you buy.

*Start from…* picks where a target is upgraded from: the cheapest way (the default), one of your
ships, or a ship target above it in the list, to plan a CCU ladder (you upgrade that target into this
one once you have it, giving it up). Move it above the target it starts from and it goes back to the
cheapest way.

*Pledges I'm melting…* plans around melting pledges, say a pack you only keep for one ship. The
pledges you tick count as melted: their ships aren't yours to upgrade any more and their value is
store credit for your targets, so add the ship you want back (the Reclaimer from an Industrial Pack)
as a target and the plan gets it with that credit. A row at the top says what you lose, LTI included,
and the status line gives the credit left over.

The *Store credit left to plan with* row adds up your store credit, the pledges you're melting and
any the plan melts, less what the targets spend, so you can plan what to spend the rest on. A target
that isn't on sale now (the Hull C) is still planned, at its last store price as a standard pledge
you can pay for with store credit, marked *When it's back on sale*. If it can be had now (a warbond,
say), that plan comes first and the estimate is under *Other ways*.

During the Intergalactic Aerospace Expo each target also shows its maker's pledge days from RSI's
schedule ("IAE 2956: Nov 19–20", "today" on the day), kept by hand in `src/iae.py`: update it for
each year's show. Under the total, an *IAE shopping list* puts each target's purchases on the day its
ship's maker is on sale, in date order, with the store credit left after each day (warbonds take new
money). Buy-backs, packs and makers with no day go under *Any time*. RSI's store is read every hour
during the show instead of every 6 hours.

*Sale alerts* (on at first): while the app runs it reads RSI's store for your target ships every
15 minutes during IAE (every 2 hours otherwise). When a target goes on sale, gets store CCUs into it or
a warbond, Windows shows a notification and a *Sale alerts* row goes to the top of the list. A target
is only compared with what the store had for it last time, so adding one already on sale isn't an
alert. It only alerts: you buy in the store yourself.
*Only from my ships* (on at first) plans upgrades of ships in your hangar only; untick it to start
from any ship, or from scratch (buy a cheap ship or buy one back, then upgrade it).
- **A ship**: upgrade one of yours through a chain of CCUs. With *Whichever*, each of your ships that
  can be upgraded is a plan of its own. It counts the CCUs in your hangar (free) and the CCUs and
  ships in your buy-back (from a Hangar Manager import on *My fleet*), store CCUs (the target's price
  less yours) and warbond CCUs (the target's warbond price less yours). Green steps are yours or from
  buy-back, amber ones are warbonds. The upgraded ship keeps your ship's insurance
- **A pack**: the Wiki's list of ship packs on sale (the discontinued ones left out), or one you add
  with *My packs…*, against getting each of its ships the cheapest way. Each of your ships can be
  upgraded into one pack ship, where that saves money; a pack ship you already have counts as got,
  and no CCU or buy-back ship is counted twice. Ships not sold on their own now are counted at their
  last store price

The Idris, Javelin and Odin only come in packs: RSI doesn't sell them on their own or let you
upgrade into them, so they aren't in *Add a target* as ships, and a pack with one says it's the only way to get it.

Upgrading or melting a ship gives it up, so a plan is ranked by what it really costs you: new money
plus the store value of the ships it gives up (each plan says which). Store credit you already have
is free.

*Pay with* picks new money, store credit, or store credit and melting pledges. Warbonds take new
money only; everything else can be paid with credit, so the best plan is the one needing the least
new money (the status line also gives the cheapest in all). Put in the store credit you have;
*Pledges I'd melt…* picks which pledges the plan may melt (at first all but LTI ones), listed by
the ship in them now, so an upgraded pledge shows its new ship. A plan melts only what it needs,
never a ship it upgrades, and shows the credit left over. *On sale now* uses only ships and warbonds UEX
lists as on sale; untick it to plan for one that comes back.

Which CCUs, warbonds and packs are on sale changes all the time and some ships are limited, so the
plan is a guide: check the pledge store before you buy.

### Ship sales
Every ship you can buy (*For sale*) or rent (*Rentals*, per day) in game, grouped by shop, or by ship
to see every shop that has it, with maker, role, cargo, crew, price and how old the price is.

*Concept ships* lists every ship that isn't flyable yet, from RSI's ship matrix and UEX: maker, focus, size,
cargo, crew, pledge price, whether RSI sells it now, how far along it is ("Hull concept complete") and whether
the PTU on your PC already has it (its own models and sounds, which LIVE doesn't: on its way). It also
lists ships the game's own files name that nobody has announced yet (the Constellation Mk V Aquila and
Taurus) and Wikelo's specials still only in the PTU (once in LIVE he trades them, so they drop off); NPC-only
craft are left out.
Pick one for its length, beam, height and mass, RSI's description and a link to its pledge page; ★ ones are
in My fleet.

### Ship loadout
A loadout calculator, like [Erkul's](https://www.erkul.games/live/calculator) but in the app. Pick a ship
(★ ones are in My fleet) and its hardpoints show grouped as pilot weapons, turrets, missiles, shields,
power plants, coolers, quantum drive and radar, with what's fitted and its main stat. Pick a hardpoint
and every part that fits it is listed, best first, with its stats, the cheapest shop and its price
(green: better than what's fitted, red: worse); click one to fit it. A gimbal can be swapped for a
fixed gun or another mount, a rack for another rack, and a rack's missiles change all at once.

The totals at the top compare your build with the stock ship: pilot and turret DPS, sustained DPS and
alpha, missiles, shield HP and regen, power and cooling made and used in combat, EM and IR signature,
quantum speed, and what the changes cost. The shopping list groups the new parts by the cheapest shop
(in the system you pick under *Shops in*). *Sold in shops only* hides parts you can only loot, earn or
pledge; *Back to stock* undoes every change. Each ship's build is kept between runs.

Ships and parts come from the Star Citizen Wiki API, which reads them from the game files (Erkul's
data comes from the same files, but Erkul doesn't share it); shop prices from UEX. A new patch shows
up once the Wiki has it.

### Make money
Every way to earn, as one row of sub-tabs: *Trade routes*, *Sell my cargo*, *Missions*, *Salvage*,
*Hauling*, *Buy orders*, *Mining* and *Refinery jobs*.

A summary line (on every page but the two trading ones) compares the best trade route for the ship
and settings on *Trade routes*, your best salvage and hauling per hour, the best ore to mine and the
best-paying contract type.
- **Missions**: every released contract in the patch: who gives it, type, system, pay, rank needed,
  whether it's repeatable, shareable or illegal, and its cooldown, grouped by type with the best pay on
  each heading. *My reputation…* sets your rank with each giver (mobiGlas → Reputation), and *Only ones
  I can take* hides contracts above it. Pick one to read its briefing and what you carry
- **Salvage**: pick a salvage ship (yours first, ★) and RMC from hull scraping or construction materials
  from structural salvage, and see every buyer with your aUEC per run and per hour. Set your hold, the
  minutes to fill it and to sell; the starting guess is rough, so time a run and put yours in.
  Construction materials are refined before they're sold, so a run is the refined SCU (your hold ×
  *Refined back* %, plus the best refinery's yield bonus from UEX) at the buyer's price, less the
  *Refining* cost (aUEC for each SCU going in). Nobody publishes either for construction material, so
  they start as measured on a Reclaimer load at ARC-L4 (4.10.2, Dinyx Solventation): 672 SCU of raw
  salvage gave 100.8 SCU (15%) for 5,375 aUEC (8 aUEC/SCU) in about 45 hours. Put in what your own jobs
  give. RMC sells as it is
- **Hauling**: pick a ship and add what you're carrying: a contract's crates (`4x8, 2x16`) or SCU of a
  commodity (`96`). Its cargo grids are drawn layer by layer with the crates in place, and beside them:
  whether it all fits, the crate mix, what to set *max crate* to at the terminal, and the space left.
  Contracts are compared by aUEC per hour and per SCU, counting extra trips when their crates don't all
  fit. Grid sizes come from the Star Citizen Wiki (from the game files); a trade route's details also say
  how its cargo goes in your ship
- **Buy orders**: what players on UEX's marketplace want to buy (its newest 500 "want to buy" posts),
  with what they pay, how many, the quality they ask for, and how you'd get it: loot it (the likeliest
  places), buy it from a shop for less than they pay (the margin), craft it, or mine it. For a
  craftable item, *Make it* lists the blueprint's materials with the cheapest trade terminal for each,
  where its ore is mined and where it's looted, and what the materials cost against what the buyer pays.
  A post asking for a quality or a crafted item only counts crafting, as a shop's or a looted one won't
  do. Posts with a price far above the shops or other buyers, or that are really selling, are marked
  odd and hidden unless *Show odd posts* is ticked. *Open post on UEX* opens it so you can message the
  buyer; agree the trade before you go
- **Piracy**: links to the two community snare planners, [CatchIT](https://catchit.specr.eu/) (SPECTRE: snare spots
  in Stanton, Pyro and Nyx, and *Prey Lanes*, the lanes worth hauling a commodity on and which you can snare) and
  [SnarePlan](https://snareplan.dolus.eu/) (DOLUS: the snare spot for several start points to one destination), and a
  shortcut to *Sell my cargo* for what you've taken. Neither tool is part of Verse Quartermaster.
- **Mining → Precision jump…**: where to cut quantum travel to drop into a chosen band of the Aaron Halo,
  Stanton's asteroid belt. Pick where you jump from, your quantum target and the band (1 to 10, with its
  rock density); it gives the coordinate to watch with `r_DisplayInfo 1` (X or Y, whichever changes
  fastest), the value to cut at and whether it rises or falls to it, the stretch where you'd still land
  in the band, the margin for error (how straight on the jump crosses the belt) and the best routes to
  that band. The jump runs in a straight line, so the drop-out is where it first meets the band's peak
  radius around the star. Stations count as their planet's centre; routes passing near the star are
  warned of, as the game may not plot them. Positions and route method by Jordessey (via
  [VerseBase](https://verse-base.com/precision-jump.html)), band survey by [cstone.space](https://cstone.space),
  as of patch 4.10.3 (`web/pjump.json`): check your first jump after a patch.
- **Mining**: what to mine and where, for the most aUEC. *What to mine* lists every ore by what a SCU
  sells for (refined for ship ores, raw for hand and ROC ores), with the best buyer, the refinery with
  the best yield bonus, the best place to find it, and its scan signature, instability and resistance.
  *Best places to mine* ranks every place by what its rocks are worth: each ore's share of the rocks
  there times its price, added up (a rough guide, since rocks also hold inert material). Places with
  the same rocks, like Pyro's numbered asteroid clusters, share one row. Pick an ore to see everywhere
  it's found, every refinery's yield for it and every buyer. Pick ship mining, ROC or by hand, and a
  system. Where ores are found comes from [Strata](https://strata.celd.space/orefinder), whose API needs
  a free key of your own: make one at [strata.celd.space/api-keys](https://strata.celd.space/api-keys)
  (Discord sign-in) and paste it into *Strata key…*. It's kept in your settings file and only sent to
  Strata. Without a key the page shows UEX's prices and refineries, and the places UEX lists for each ore
- **Refinery jobs**: your jobs at refineries, with time left and what they're worth. With *Read
  screenshots* on (at first), take a screenshot of a refinery's work order and the job goes on the list
  by itself, or fills in one you typed: Windows' own text recognition reads the station, each material
  with the SCU it yields, and the time left (`src/refscreen.py`). The game doesn't log work orders, so
  the screen is the only place they show. It watches the game's screenshots folder and Windows'
  Screenshots folder (Win+Print Screen, and Win+Shift+S). The game's own screenshots are black with HDR
  on. *Then recycle them* sends each screenshot it read as a work order to the Recycle Bin, never your
  other screenshots. Input and cost aren't on that screen: add them with *Edit*

Mission pay is the contract's base reward from the game files. About two thirds of contracts have
none listed because the game works it out when it offers them; *With pay listed* hides those. Some
givers put the rank in the title ("Senior Rank - Large Cargo Haul"); those are read from it.


Trading:
- **Trade routes**: pick your ship (cargo SCU filled in), budget and the station you're at, and see what
  to buy there, where to sell it and the profit. Filters for auto-loading (any, where you buy, both
  ends), staying in one system, illegal and volatile goods and how old a price may be; sort by profit
  per trip, per Gm flown, or return. *Then carry* shows the best trip out of where you sell, so you
  don't fly back empty
- **Sell my cargo**: say what you're carrying and how many SCU, and see every place that buys it, best
  total first, with distance, how much they'll take and your profit if you enter what you paid

The SCU per trip is the lowest of your hold, what your budget buys, the seller's stock and the buyer's
demand (amber when it isn't the hold; hover to see why).

### Items & crafting
Two sub-tabs, *Item finder* and *Crafting*.

#### Item finder
Search any item (armor, clothing, weapons and attachments, ship parts, food, ships) and see every way
to get it: in-game shops with price and location, the player-to-player market, where it can be looted
(every place with a loot spot for it, how many spots, the chance at least one has it and the best
chance per spot or crate, and what it's found in), and whether it's craftable (with a button to its
Crafting entry). The system picker filters shops and loot places.

#### Crafting
Search the patch's blueprints by name or category and pick one to see what it needs, how long it
takes, and every mission that can reward it: who gives it, type, system, pay, rank needed, whether
it's repeatable or illegal, and the chance per completion.

## Star Citizen 5.0: live game data

5.0 can serve live game data to programs on the same PC. With it on, three tabs follow the game; without
it nothing changes. Turn it on in the game channel's `user.cfg` (e.g. `StarCitizen\LIVE\user.cfg`) and
restart the game: `server.game.telemetry.enabled = 1` (the console command does nothing while the game
runs). The game then logs where its server is in `Game.log`, which the app reads (`game_live.py`,
`sc_telemetry.py`; standard library only, reading only, this PC only).

- **Ship loadout, Trading and Salvage pick the ship you sit in.** Once per boarding: a ship you pick by
  hand stays until you board another. Trading fills in its cargo SCU too, and Salvage only follows
  salvage ships. A ship UEX names very differently from the game (the Ares Star Fighter) isn't matched.
- **Trading → Use my balance** keeps the budget at your aUEC balance in game.
- **Trading → Sell my cargo → Holding** lists the cargo you've bought in game and not sold yet, from
  the app's record (`cargo.json`, read from Game.log while the game runs), kept across sessions, so cargo left in a station's storage
  for days is still there, LIVE and PTU apart. Pick one to fill in what it is, how much, what you paid
  and *I'm at* (where it's kept); *Remove* takes a lot off the record if it was lost.
  Below the table, **Your trades vs UEX** checks the prices this tab uses: each of your recent trades
  (the price the game actually charged or paid, from the same record) next to UEX's price at that
  terminal, with ✓ within 3% or how far off UEX is and how old its price is.
- **Make money** puts what you've really made on its summary line: *In game since 14:05: +1,250,000 aUEC
  (553,000 aUEC/h), spent 300,000 aUEC*, from every change to your balance since the app started
  reading (sales, mission pay, refinery sales, transfers, fines and purchases all count).

## While the game runs (game companion)

The app also does what the old SC Log Overlay did, without its panel (`game_companion.py`, `gamelog.py`).
Its files are in `%LOCALAPPDATA%\sc-planner\game`; the first start copies the overlay's history from
`%APPDATA%\sc-log-overlay` (the overlay's own folder is left as it was).

Turn it on with the **Game companion** switch at the top right (off for a new install; a setup from
before the switch keeps it on). Off, it reads nothing from the game and writes nothing. Setting up the
game for it: [GAME-SETUP.md](GAME-SETUP.md).

- **While it's on:** reads `Game.log` for deaths, downs, crimes and sales, this session and the whole patch (earlier
  sessions from `logbackups`), keeps money per session from telemetry (`money.json`), one line per finished
  session (`sessions.jsonl`) and the cargo record above, and writes `stats.json` for the cockpit data screen.
- **Switches** at the top right, kept in `config.json` under `"game"`:
  - **Scan overlay** (`overlay`): mining and salvage scans in a small always-on-top box over the game
    (`scan_overlay.py`), for when there's no data screen; it scans while the game runs and is in front,
    and never takes the game's focus. Drag it to move it (`overlay_pos`). Needs Borderless or Windowed.
  - **SignalRGB** (`signalrgb`): the threat lights below, through SignalRGB.
  - **Discord** (`discord`): your ship and where you are on your Discord profile while the game runs
    (`discord_presence.py`, through the Discord app's local pipe; nothing to install). `discord_where`
    false shows only the system. Anyone who can see your profile sees where you are.
- **Off unless turned on**, in `config.json` under `"game"`:
  `{"scans": true, "crimestat": true, "lights": true, "open_datascreen": true, "open_window": true, "close_with_game": true}`
  - `scans`: reads mining and salvage scan signatures off the screen with Windows' own OCR while the data
    screen's MINING or SALVAGE page is open (`scans.json`, names from `signatures.json`)
  - `crimestat`: reads the CrimeStat badge off the screen, for the highest this patch
  - `lights`: SignalRGB (or OpenRGB) and VIRPIL sticks go amber when you're targeted and red on a missile
    lock or a hit, from the seated ship's warning lights
  - `open_datascreen` / `close_with_game`: opens the data screen (its Start menu shortcut, *SC Data Screen*)
    when the game starts, and closes it, and this app's window, 15 s after the game exits
  - `open_window`: opens this app's window when the game starts (with `--background` at login, the app
    is already running, so it comes up with the game and goes with it)

`VerseQuartermaster.exe --background` starts the app with no window, for starting at login; running it the
usual way then opens the window. `GET /api/game` shows what it's doing; `POST /api/game/reset-patch`
counts this patch's stats from now on.

## Data

| Source | Used for | Cached |
|---|---|---|
| [UEX](https://uexcorp.space) | Commodity prices with stock and demand, stations (auto-load, box sizes), ships (role, size, concept, loaners), pledge store prices, distances, shop prices for items and ships, rentals, salvage sell prices, the player marketplace, where ores are mined | 30 min to a week |
| [SC Trade Tools](https://sc-trade.tools) | Crowdsourced commodity reports (last 14 days); a newer report wins over UEX's | 30 min |
| [Star Citizen Wiki](https://starcitizen.tools/List_of_ship_packages) | Ship packs: price and ships | a week |
| [Star Citizen Wiki API](https://api.star-citizen.wiki) | Ship and item stats, blueprints, missions (pay, rank, giver) and their reward pools, lootable items | a day to a week |
| [Loot Verse](https://loot-verse.com) | Where loot spawns: places, loot spots and chances, from the game files (LIVE) | a week |
| [Strata](https://strata.celd.space/orefinder) (celd.space) | Ores (rarity, signature, instability, resistance) and every place each is found, with its share of the rocks, from the game files. Needs your own free API key; non-commercial use only. Data from celd.space / Strata Mining Tools | a week |
| Jordessey, via [VerseBase](https://verse-base.com/precision-jump.html); [cstone.space](https://cstone.space) | Precision jump: Stanton's anchor positions and the route method (Jordessey); the Aaron Halo's band radii and density (cstone.space's survey) | built in |
| [Hangar Manager](https://exrelax.github.io/star-citizen-hangar-manager/) | Your pledges, CCUs and buy-back, read from the browser extension's storage on this PC | read on import |

Prices are player-reported, so each one shows its age: check the terminal before you buy. Commodity
prices more than 3× off what other places report are skipped as typos (hover *typos skipped* in the
status bar), and a stock of 0 counts as out of stock.

Crafting odds: each reward pool that pays out gives one of its blueprints, and the game files weigh
every blueprint in a pool the same, so a blueprint in a pool of 7 is about 14% per completion. The
lists load at start (about 13 requests); a mission's pools are fetched when you pick a blueprint and
kept for the patch.

Loot: the Wiki says whether an item is lootable; Loot Verse's page carries its whole data pack, and
`src/lootplaces.py` works out each item's places from it the same way the site does (about 10 MB
and 15 s, once a week), keeping the 50 best places per system. Only spots the game files tie to a
place are counted, so NPC drops, mission rewards and ship wrecks' cargo aren't listed. Spawns are
random: a place with 48% has the item in one of its spots about half the time.

Not modelled: quantum fuel, travel time, loading fees and Hull-series docking.

Data and settings are kept in `%LOCALAPPDATA%\sc-trade`, `%LOCALAPPDATA%\sc-loadout` and
`%LOCALAPPDATA%\sc-planner` (on Linux, `~/.cache` and `~/.config`).

## Run from source

**On Linux** (Star Citizen under Wine, as the LUG Helper installs it in `~/Games/star-citizen`) the app
runs the same way. Owned blueprints come from the game logs: *Scan game logs* on the Crafting tab reads
every `Game.log` and `logbackups` file again (VQ also reads new logs by itself). The older in-game
fabricator scan (`fabricator_scan.py`, no longer on a button) needed Tesseract (`brew install tesseract`)
and the game in Wine's X11 mode: `linux_desk.py` reads the game's window with libX11, steers a virtual mouse (uinput,
which Bazzite lets the logged-in user make) because Wayland won't let one program move the mouse for
another, and asks `linux/vq-wine-input.exe` (built from `linux/vq-wine-input.c` with mingw) where the
game's window is and whether it's in front.

Python 3.10+ and nothing else (no packages to install):

```
python src/quartermaster.py              # opens the page in a browser tab
python src/quartermaster.py --no-window  # just the server: open the address it prints in any browser
```

How it fits together:
- The data and the sums are plain Python: `fleet.py`, `ccu.py`, `ships.py`, `money.py`, `buyorders.py`,
  `itemfinder.py`, `crafting.py` and `lootplaces.py`, and the trade planner (`trade.py`, `tradedata.py`, `routes.py`)
- `web_fleet.py`, `web_items.py`, `web_apps.py` and `web_money.py` hold a view per tab: what the tab shows
  for its settings and the row you pick, as JSON (`web_common.py` has what they share)
- `server.py` serves the page and the views' JSON; `quartermaster.py` starts it and opens a browser tab
- `src/web/` is the page: `index.html`, `style.css` and `app.js`

### Tests

`tests/fake_api.py` is a small made-up copy of the UEX, Wiki, Loot Verse and Strata APIs, and
`tests/fake_hangar.py` a made-up Hangar Manager store (a LevelDB folder as Edge writes it), so the app
runs offline with settings in a throwaway folder:

```
python tests/run_fake.py 47900            # the app on made-up data, at http://127.0.0.1:47900/
python tests/test_api.py 47900            # every tab's actions, checked
python tests/test_hangarmanager.py        # reading Hangar Manager's store (LevelDB, Snappy)
python tests/test_page.py 47900 shots/    # clicks through the page in Chromium (Playwright), screenshots
```

## Build the Windows exe

```
powershell -ExecutionPolicy Bypass -File windows\build.ps1
```

Needs Python 3.12+; it sets up PyInstaller 6.11.1 in `windows\build\venv` and writes
`windows\dist\VerseQuartermaster.exe` (with the page from `src\web` inside it) and `-windows.zip`. With `codesign.pem` and
`codesign.key` in `-SigningDir` (default `%SC_LOADOUT_SIGNING%`, else `%USERPROFILE%\sc-loadout-signing`)
it signs the exe and adds the certificate installer to the zip; without them it builds unsigned.

## Licence

Copyright © Valkyrie_41. GPL v3, see [LICENSE](LICENSE).

Community tool, not affiliated with Cloud Imperium Games or Roberts Space Industries. Star Citizen is
a trademark of Cloud Imperium Rights LLC.
