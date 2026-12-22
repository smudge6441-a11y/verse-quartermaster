## New

- **Your ships' own names on the data screen.** Give a ship a nickname in *My fleet* and FLIGHT shows it in place of
  the model, with the model underneath. The game doesn't send custom names, so you type them in once. If you own two of the
  same model it shows the model, as there's no telling which one you're in.

## Fixed

- **The SALVAGE page's prices.** It showed the highest price anywhere, even in another system or at a shop that was
  full. Now it picks the best place in the system you're in that isn't nearly full, and uses what you've read off a
  terminal yourself over older reports. The age beside each price is when it was reported. Before, it was when the app
  downloaded it.
- Importing your hangar no longer wipes the nicknames you've given your ships.
- The terminal reader copes with a long name running up against the stock, like Construction Materials.

## Known problems

- Ship ammunition, and a name printed over its own stock number, are still often left out when a terminal is read.
- If you pick only some of your boxes to sell, *Holding* can count the whole load as sold.

## Updating

Replace your old `verse-quartermaster.pyz` with this one. Your settings are kept.
