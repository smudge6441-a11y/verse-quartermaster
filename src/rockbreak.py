"""Whether your mining laser can break a rock. The rock needs a fifth of its mass in laser power, more the more it
resists: power = 0.2 x mass / (1 - resistance). It's the sum players worked out by testing (github.com/mort13/BreakabilityChart).
The lasers are the game's own numbers, 5.0, from the Star Citizen Wiki: (name, size, least and most power, what it does to
the rock's resistance in %). Modules and gadgets aren't counted."""
LASERS = (("Arbor MH1", 1, 117, 2340, 25), ("Helix I", 1, 780, 3900, -30), ("Hofstede-S1", 1, 130, 2600, -30), ("Impact I", 1, 520, 2600, 10),
          ("Klein-S1", 1, 468, 3120, -45), ("Lancet MH1", 1, 624, 3120, 0), ("Pitman", 1, 780, 3900, 25),
          ("Arbor MH2", 2, 145, 2900, 25), ("Helix II", 2, 1232.5, 4930, -30), ("Hofstede-S2", 2, 406, 4060, -30), ("Impact II", 2, 1015, 4060, 10),
          ("Klein-S2", 2, 870, 4350, -45), ("Lancet MH2", 2, 1087.5, 4350, 0))
SHIPS = {"prospector": 1, "golem": 1, "mole": 2}     # the size each takes


def laser(name):
    return next((x for x in LASERS if x[0] == name), LASERS[0])


def verdict(mass, resistance, which, counted=False):
    """{"need": power, "set": % of the laser's most, "can", "least": % it can't go under, "resistance": what's left of it}.
    resistance in %; counted: it's the coloured number, which has your laser in it already."""
    _, _, least, most, change = laser(which)
    r = max(0.0, min(1.0, resistance / 100 * (1 if counted else 1 + change / 100)))
    need = float("inf") if r >= 1 else 0.2 * mass / (1 - r)
    return {"need": need, "set": need / most * 100, "can": need <= most, "least": least / most * 100, "resistance": r * 100}
