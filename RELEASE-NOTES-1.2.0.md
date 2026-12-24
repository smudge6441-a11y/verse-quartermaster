## New

- **All your hauling contracts on one page.** The data screen has a HAULING page. It lists every contract you've
  accepted, with your next stop, what to load and drop there, and what you've earned. You can see whether it all fits
  your ship, and which stops a Hull C can't load at. Cargo lost with your ship is marked.
- **A *Plan* page in *My fleet*** for the ships you want next. Choose how you'd get each one (aUEC, store credit, an
  upgrade or a melt) and it adds up the cost. It also shows when the next buy-back tokens come.
- **`--setup`** fetches the optional extras for you, so you don't need pip. It tells you if anything is still missing.
- **A *Refresh* on every Careers page.** The *Refresh* buttons now say when they're working, when they're done and when
  they've failed.
- ***Read screenshots again*** on *Refinery jobs* looks for jobs that were missed.

## Fixed

- Refinery work orders could be missed on Arch and CachyOS. Tesseract's language file there is a bigger one that
  misreads the game's terminals. Run `--setup` once to get the right one.
- A refinery job could come out at millions of SCU, because two numbers were read as one.
- When a terminal's list cut a price off at the bottom, it could be read as a much smaller price. Those lines are left
  out now.
- You can match ships that UEX doesn't list yet, such as the Greycat MFC. They come from RSI's ship list.
- *Refresh* did nothing on the *Wikelo* page, and never updated the ships' cargo grids.
- After a crash, the data screen could say it was already open when it wasn't.

## Known problems

- The refinery fixes were tested on saved screenshots, not on a new job in the game. If yours is missed or wrong, please
  open an issue.
- Ship ammunition is still often left out when a terminal is read. So is a name printed over its own stock number.
- A single-digit stock can be misread. Those lines are marked, so check them before you send them to UEX.

## Updating

Replace your old `verse-quartermaster.pyz` with this one, then run:

```
python3 verse-quartermaster.pyz --setup
```

Your settings are kept.
