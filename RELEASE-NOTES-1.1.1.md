Mostly fixes for reading commodity terminals in Pyro, which 1.1.0 got badly wrong.

## Fixed

- **Pyro's orange terminals can be read.** They're seen at an angle and use a different font for prices, so 1.1.0
  missed most lines and got some prices wrong. It now straightens the picture and reads each digit by its shape. A line
  it can't make out is left out and counted as missed.
- Checkmate is recognised as the station you're at. Other stations that UEX calls "... Station" and the game doesn't
  should be too.
- Names that run over two lines, like Agricultural Supplies, are read as one.
- **Salvage** shows a hangar or pad that fits your ship before the docking port. It says "docking port only" when
  that's the only way in.

## Changed

- The data screen shows your ship as a solid hull again. The wireframe was hard to make out on a small screen.

## Known problems

- Ship ammunition and some long names are often left out, because the dimmed text is hard to read. Add them on
  UEX's site if you want to report them.
- If you pick only some of your boxes to sell, *Holding* can count the whole load as sold.

## Updating

Replace your old `verse-quartermaster.pyz` with this one. Your settings are kept.
