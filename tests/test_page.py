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
        """A header button, or a sub-tab of a tab group (Careers, Items & crafting) by its label."""
        if pg.locator(f'#tabs button[data-tab="{name}"]').count():
            pg.click(f'#tabs button[data-tab="{name}"]')
        else:
            pg.click(f'#tabs button[data-tab~="{name}"]')
        pg.wait_for_timeout(900)

    def sub(label):
        pg.click(f'main > .tab.on > .subtabs button:text-is("{label}")')
        pg.wait_for_timeout(1000)

    tab("fleet"); shot("1-fleet")
    if not pg.locator("#hangar .card").count() or not pg.locator(".readout > div").count():
        errors.append("no hangar cards or readout")
    pg.click("#hangar .card >> nth=0")
    if pg.locator("#hangar .card.sel").count() != 1 or pg.locator('[data-js="edit-ship"]').is_disabled():
        errors.append("a clicked card isn't picked")
    pg.click('section[data-tab="fleet"] .pages nav button[data-p="mods"]'); shot("1b-fleet-modules")
    pg.click('section[data-tab="fleet"] .pages nav button[data-p="plan"]')
    pg.click('[data-js="plan-add"]'); pg.wait_for_selector("#modal .combo input"); pg.wait_for_timeout(300)
    pg.click("#modal .combo input"); pg.keyboard.type("carrack"); pg.keyboard.press("Enter")
    pg.click('#modal button:text-is("OK")'); pg.wait_for_timeout(800); shot("1d-fleet-plan")
    if pg.locator('section[data-tab="fleet"] [data-t="plan"] tr.pick').count() != 1:
        errors.append("a planned ship isn't in the plan")
    pg.click('section[data-tab="fleet"] .pages nav button[data-p="ships"]')
    pg.dblclick('section[data-tab="fleet"] [data-t="ships"] tr.pick >> nth=0'); shot("1c-fleet-edit")
    pg.keyboard.press("Escape")
    tab("ships"); shot("3-ships")
    tab("trade"); sub("Trade routes")
    pg.click('section[data-tab="trade"] .combo[data-c="ship"] input'); pg.keyboard.type("hercules"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(1200); shot("5-trade")
    sub("Sell my cargo")
    pg.click('section[data-tab="trade"] .combo[data-c="cargo"] input'); pg.keyboard.type("agric"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(900); shot("5b-trade-sell")
    sub("Salvage"); shot("6-money")
    for p_ in ("Salvage", "Ship cargo layout", "UEX buy orders", "Mining"):
        sub(p_); shot(f"6-money-{p_.lower()}")
        if p_ == "UEX buy orders" and pg.locator('section[data-tab="money"] [data-t="orders"] tr.pick').count():
            pg.click('section[data-tab="money"] [data-t="orders"] tr.pick >> nth=0'); shot("6-money-order")
    tab("finder"); sub("Item finder")
    pg.fill('section[data-tab="finder"] input[data-c="search"]', "arden"); pg.wait_for_timeout(1200); shot("7-finder")
    pg.click('section[data-tab="finder"] [data-js="to-craft"]'); pg.wait_for_timeout(1800); shot("8-crafting-from-finder")
    sub("Crafting")
    pg.fill('section[data-tab="crafting"] input[data-c="search"]', ""); pg.wait_for_timeout(800)
    pg.click('section[data-tab="crafting"] [data-t="bps"] tr.pick >> nth=1'); pg.wait_for_timeout(1500); shot("8-crafting")
    craft = 'section[data-tab="crafting"] '
    box = craft + '[data-t="bps"] tr.pick:has-text("Arden-SL Helmet") td:nth-child(4)'
    pg.click(box); pg.wait_for_timeout(700); shot("8-crafting-ticked")
    if pg.inner_text(box) != "☑":
        errors.append("crafting: a click doesn't tick the box")
    pg.click(craft + '[data-t="bps"] tr.pick:has-text("Arden-SL Helmet") td:nth-child(1)'); pg.wait_for_timeout(700)
    pg.click(craft + '[data-js="own"]'); pg.wait_for_timeout(700)
    if pg.inner_text(box) != "☐":
        errors.append("crafting: the button doesn't take the tick off")
    pg.focus(craft + '[data-t="bps"]'); pg.keyboard.press("Space"); pg.wait_for_timeout(700)
    if pg.inner_text(box) != "☑":
        errors.append("crafting: Space doesn't tick the picked one")
    sub("Dismantle")
    dis = 'section[data-tab="dismantle"] '
    pg.fill(dis + 'input[data-c="search"]', "titan"); pg.wait_for_timeout(1200); shot("8a-dismantle")
    if (got := pg.locator(dis + '[data-t="items"] tr.pick td:first-child').all_inner_texts()) != ["FS-9 LMG", "Bracer Helmet Grey"]:
        errors.append(f"dismantle: titanium's items, the most first: {got}")
    if "Dismantles into: 0.6 SCU Titanium" not in pg.inner_text(dis + '[data-h="head"]'):
        errors.append("dismantle: the first item isn't picked")
    pg.fill(dis + 'input[data-c="search"]', ""); pg.wait_for_timeout(900)
    if (got := pg.locator(dis + '[data-t="metals"] tr.pick td:first-child').first.inner_text()) != "All metals":
        errors.append(f"dismantle: {got} is above All metals")
    pg.click(dis + '[data-t="metals"] tr.pick:has-text("Agricium")'); pg.wait_for_timeout(900)
    pg.click(dis + '[data-js="to-craft"]'); pg.wait_for_timeout(1200)
    if "Killshot Rifle" not in pg.inner_text('section[data-tab="crafting"] [data-h="head"]'):
        errors.append("dismantle: Show in Crafting doesn't show the item")
    sub("Wikelo")
    pg.click('section[data-tab="wikelo"] [data-t="contracts"] tr.pick >> nth=0'); pg.wait_for_timeout(900)
    pg.click('section[data-tab="wikelo"] [data-t="needs"] tr.pick >> nth=2'); pg.wait_for_timeout(600); shot("8b-wikelo")
    pg.click('section[data-tab="wikelo"] [data-js="to-finder"]'); pg.wait_for_timeout(1200); shot("8c-wikelo-to-finder")
    # Enter on a dialog's Cancel cancels, and still confirms from anywhere else
    for focus, want in (("button:text-is('No')", "no"), (".body", "yes")):
        pg.evaluate("window.answer = null; void dialog('Sure?', 'Really', [['no', 'No'], ['yes', 'Yes', true]]).then(v => { window.answer = v; })")
        pg.wait_for_timeout(100)        # the dialog puts the focus on Yes first
        if want == "no":
            pg.focus("#modal .buttons " + focus)
        else:
            pg.evaluate("document.activeElement.blur()")
        pg.keyboard.press("Enter"); pg.wait_for_timeout(100)
        if (got := pg.evaluate("window.answer")) != want:
            errors.append(f"dialog: Enter gave {got}, not {want}")
    # light theme and a phone-ish width, to see nothing breaks
    pg.emulate_media(color_scheme="light"); tab("money"); sub("Trade routes"); shot("9-light-trade")
    pg.set_viewport_size({"width": 1100, "height": 760}); sub("Mining"); shot("9b-narrow-money")
    b.close()
print("\n".join(errors) if errors else "No page errors.")
sys.exit(1 if errors else 0)
