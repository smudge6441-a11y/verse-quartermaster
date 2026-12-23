## Fixed

- **Selling only some of your boxes.** *Holding* used to count the whole load as sold. When you sell straight from the
  ship or a hangar, the game logs everything you have there as the quantity, with the boxes you picked in a list after it.
  The list is what counts now, so *Holding* shows what's left and the price per SCU is right.

Part sales recorded by an older version stay as they were. If *Holding* lost cargo you still have, it won't come back
by itself.

## Known problems

- Ship ammunition, and a name printed over its own stock number, are still often left out when a terminal is read.

## Updating

Replace your old `verse-quartermaster.pyz` with this one. Your settings are kept.
