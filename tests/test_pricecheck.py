"""Price check (src/pricecheck.py): matching OCR lines to item names, the card, and (on Windows with OCR) a
made-up game screen read around the pointer:  python tests/test_pricecheck.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import pricecheck  # noqa: E402

fails = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        fails.append(what)


def shop(name, system, buy=0, sell=0, per=None):
    r = {"shop": {"name": name, "system": system}, "buy": buy, "sell": sell}
    if per:
        r["per"] = per
    return r


ITEMS = {
    "arclight pistol": {"name": "Arclight Pistol", "cat": "Weapons · Personal Weapons", "market": [],
                        "shops": [shop("Checkmate Station", "Pyro", buy=1010), shop("Everus Harbor", "Stanton", sell=430),
                                  shop("HUR-L4", "Stanton", sell=435)]},
    "orc-mkv core": {"name": "ORC-mkV Core", "cat": "Armor", "shops": [shop("Area18", "Stanton", buy=900)], "market": []},
    "orc-mkx core": {"name": "ORC-mkX Core", "cat": "Armor", "shops": [shop("Area18", "Stanton", buy=950)], "market": []},
    "quantainium (raw)": {"name": "Quantainium (Raw)", "cat": "Commodities", "market": [],
                          "shops": [shop("MIC-L5", "Stanton", sell=55000, per="SCU")]},
    "deadrig 'noxious' shotgun": {"name": 'Deadrig "Noxious" Shotgun', "cat": "", "market": [
        {"op": "sell", "price": 90000, "currency": "UEC"}, {"op": "sell", "price": 80000, "currency": "UEC"},
        {"op": "buy", "price": 70000, "currency": "UEC"}], "shops": []},
    "no price": {"name": "No Price Thing", "cat": "", "shops": [], "market": []},
}
m = pricecheck.Matcher(ITEMS)
check("no price thing" not in m.items, "items with no price left out")
check(m.match("Arclight Pistol")[1]["name"] == "Arclight Pistol", "exact name")
check(m.match("ARCLIGHT PISTOL")[1]["name"] == "Arclight Pistol", "any case")
check(m.match("Arc1ight Pisto1")[1]["name"] == "Arclight Pistol", "OCR misreads (1 for l)")
check(m.match("Quantanium (Raw)")[1]["name"] == "Quantainium (Raw)", "UEX's spelling found from the game's")
check(m.match("Deadrig 'Noxious' Shotgun")[1]["name"] == 'Deadrig "Noxious" Shotgun', "quote marks ignored")
check(m.match("ORC-mkX Core")[1]["name"] == "ORC-mkX Core", "a near twin: the exact one wins")
check(m.match("Sell Buy Inventory") is None, "UI words: no match")
check(m.match("12,720") is None, "numbers: no match")
b = m.best([("INVENTORY", 300), ("Arclight", 30), ("Pistol", 40), ("Mass 2.1 kg", 90)])
check(b and b[1]["name"] == "Arclight Pistol", "a name wrapped over two lines")
b = m.best([("Arclight Pistol", 250), ("ORC-mkV Core", 15)])
check(b and b[1]["name"] == "ORC-mkV Core", "two names: the one by the pointer")

c = pricecheck.card(ITEMS["arclight pistol"])
check(c["sell"][0] == (435, "HUR-L4 · Stanton") and c["buy"][0][0] == 1010 and c["cat"] == "Personal Weapons",
      f"card: best sell first, cheapest buy {c}")
c = pricecheck.card(ITEMS["quantainium (raw)"])
check(c["per"] == "SCU" and not c["buy"], "card: commodity per SCU")
c = pricecheck.card(ITEMS["deadrig 'noxious' shotgun"])
check(c["market"] == [("Player sells from", 80000, "UEC", "2 posts"), ("Player buys up to", 70000, "UEC", "1 post")],
      f"card: player market {c['market']}")

# On Windows with its OCR: a game-like screen, read around the pointer
try:
    from game_companion import ocr_engine
    engine = ocr_engine()
except Exception:
    engine = None
if engine:
    import asyncio
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1100, 520), (12, 20, 28))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype("arial.ttf", 22)
    small = ImageFont.truetype("arial.ttf", 16)
    d.text((40, 30), "PERSONAL INVENTORY", font=small, fill=(120, 170, 200))
    d.text((40, 120), "ORC-mkV Core", font=font, fill=(220, 230, 240))
    d.text((40, 170), "Arclight Pistol", font=font, fill=(220, 230, 240))
    d.text((40, 220), "Quantanium (Raw)", font=font, fill=(220, 230, 240))
    d.text((420, 170), "Mass 2.1 kg   Volume 0.04 SCU", font=small, fill=(140, 150, 160))
    loop = asyncio.new_event_loop()
    lines = pricecheck.PriceCheck.read(loop, engine, img, (120, 182))     # the pointer on "Arclight Pistol"
    b = m.best(lines)
    check(b and b[1]["name"] == "Arclight Pistol", f"OCR: the name by the pointer ({b and b[1]['name']}; lines {lines})")
    lines = pricecheck.PriceCheck.read(loop, engine, img, (100, 232))
    b = m.best(lines)
    check(b and b[1]["name"] == "Quantainium (Raw)", f"OCR: another name by the pointer ({b and b[1]['name']})")
else:
    print("skip OCR test: no Windows OCR here")

print("\nAll passed." if not fails else f"\nFAILED: {fails}")
sys.exit(1 if fails else 0)
