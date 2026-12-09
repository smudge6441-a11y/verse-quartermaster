"""Opens the page of a running app (tests/run_fake.py) in Chromium, clicks through every tab, and
saves a screenshot of each:  python tests/test_page.py [PORT] [OUT_DIR]"""
import sys
from playwright.sync_api import sync_playwright

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 47900
OUT = sys.argv[2] if len(sys.argv) > 2 else "."
errors = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1700, "height": 950}, color_scheme="dark")
    pg.on("pageerror", lambda e: errors.append(f"page error: {e}"))
    pg.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))
    pg.goto(f"http://127.0.0.1:{PORT}/")
    pg.wait_for_timeout(1500)

    def shot(name):
        pg.wait_for_timeout(700)
        pg.screenshot(path=f"{OUT}/{name}.png")

    def tab(name):
        """A header button, or a sub-tab of a tab group (Make money, Items & crafting) by its label."""
        if pg.locator(f'#tabs button[data-tab="{name}"]').count():
            pg.click(f'#tabs button[data-tab="{name}"]')
        else:
            pg.click(f'#tabs button[data-tab~="{name}"]')
        pg.wait_for_timeout(900)

    def sub(label):
        pg.click(f'main > .tab.on > .subtabs button:text-is("{label}")')
        pg.wait_for_timeout(1000)

    tab("fleet"); shot("1-fleet")
    pg.click('section[data-tab="fleet"] .pages nav button[data-p="bb"]'); shot("1b-fleet-buyback")
    pg.click('section[data-tab="fleet"] .pages nav button[data-p="ships"]')
    pg.dblclick('section[data-tab="fleet"] [data-t="ships"] tr.pick >> nth=0'); shot("1c-fleet-edit")
    pg.keyboard.press("Escape")
    tab("ccu")
    pg.click('section[data-tab="ccu"] .combo[data-c="add"] input')
    pg.keyboard.type("carr"); shot("2a-ccu-combo")
    pg.keyboard.press("Enter"); shot("2-ccu")
    tab("ships"); shot("3-ships")
    tab("loadout")
    pg.click('section[data-tab="loadout"] .combo[data-c="ship"] input'); pg.keyboard.type("gladius"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(1500)
    pg.click('section[data-tab="loadout"] [data-t="slots"] tr.pick >> nth=1'); pg.wait_for_timeout(900)
    pg.click('section[data-tab="loadout"] [data-t="parts"] tr.pick >> nth=1'); pg.wait_for_timeout(900); shot("4-loadout")
    pg.click('section[data-tab="loadout"] [data-a="reset"]')
    tab("trade"); sub("Trade routes")
    pg.click('section[data-tab="trade"] .combo[data-c="ship"] input'); pg.keyboard.type("hercules"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(1200); shot("5-trade")
    sub("Sell my cargo")
    pg.click('section[data-tab="trade"] .combo[data-c="cargo"] input'); pg.keyboard.type("agric"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(900); shot("5b-trade-sell")
    sub("Missions"); shot("6-money")
    for p_ in ("Salvage", "Hauling", "Buy orders", "Mining"):
        sub(p_); shot(f"6-money-{p_.lower()}")
    pg.click('section[data-tab="money"] [data-js="ranks"]', timeout=2000) if False else None
    tab("finder"); sub("Item finder")
    pg.fill('section[data-tab="finder"] input[data-c="search"]', "arden"); pg.wait_for_timeout(1200); shot("7-finder")
    pg.click('section[data-tab="finder"] [data-js="to-craft"]'); pg.wait_for_timeout(1800); shot("8-crafting-from-finder")
    sub("Crafting")
    pg.fill('section[data-tab="crafting"] input[data-c="search"]', ""); pg.wait_for_timeout(800)
    pg.click('section[data-tab="crafting"] [data-t="bps"] tr.pick >> nth=1'); pg.wait_for_timeout(1500); shot("8-crafting")
    sub("Wikelo")
    pg.click('section[data-tab="wikelo"] [data-t="contracts"] tr.pick >> nth=0'); pg.wait_for_timeout(900)
    pg.click('section[data-tab="wikelo"] [data-t="needs"] tr.pick >> nth=2'); pg.wait_for_timeout(600); shot("8b-wikelo")
    pg.click('section[data-tab="wikelo"] [data-js="to-finder"]'); pg.wait_for_timeout(1200); shot("8c-wikelo-to-finder")
    # light theme and a phone-ish width, to see nothing breaks
    pg.emulate_media(color_scheme="light"); tab("money"); sub("Trade routes"); shot("9-light-trade")
    pg.set_viewport_size({"width": 1100, "height": 760}); sub("Missions"); shot("9b-narrow-money")
    b.close()
print("\n".join(errors) if errors else "No page errors.")
