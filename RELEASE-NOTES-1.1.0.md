Trade routes got most of the attention this time, along with reading commodity terminals off the screen.

## New

**Read a terminal from a screenshot.** Put `python3 verse-quartermaster.pyz --terminal` on a key and press it at a
commodity terminal. Quartermaster cuts out the shop's list, reads the prices and stock, and your trade routes use
them over older reports. It needs Tesseract and Pillow. The README has the setup.

**Send it to UEX.** *UEX…* at the top shows what was read beside the picture, so you can check it and send it as one
report. You need a UEX Datarunner account and your own keys. Nothing goes until you press Send.

**Reported stock on Trade routes.** Each run shows how much the seller had. *Well stocked only* skips low ones, *No
stock there* hides a place you found empty, and *Go easy on old stock* plans on less the older the report is.

**Where I am now.** A new choice under *I'm at* that follows you between stations (needs telemetry).

**The RSI Galaxy's cargo** comes from the modules you own.

## Fixed

- *Fly this run* did nothing if the app had restarted with its page open, and a refresh could change the route you'd picked.
- Sales of part-filled boxes were recorded as full ones.
- A sale at 0 aUEC no longer counts in the price check.
- Discord shows "Playing Star Citizen".

## Updating

Replace your old `verse-quartermaster.pyz` with this one. Your settings are kept.

The terminal reader has only been used on KDE with a 5120x1440 screen so far. If it misses things on yours, please
open an issue and attach the picture (check your balance isn't in it).
