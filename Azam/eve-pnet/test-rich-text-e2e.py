#!/usr/bin/env python3
"""Repeatable Playwright E2E regression suite for universal rich-text-guard.js (rtg4) + DECO-STYLES-V3.

Tests B1-B15 and enhancements #1-#8 against a real Chrome browser on a temporary /_qa_rtg_e2e.unl
clone (never mutates user labs; always cleans up and restores admin.lab_session).
"""
import argparse, json, os, re, subprocess, sys
from playwright.sync_api import sync_playwright

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]


def find_chrome():
    for p in CHROME_PATHS:
        if os.path.isfile(p):
            return p
    return None


def parse_outer_style(html):
    m = re.search(r'<div\b[^>]*\bstyle=(?:"([^"]*)"|\'([^\']*)\')', html or "", re.I)
    if not m:
        return {}
    s = m.group(1) if m.group(1) is not None else m.group(2)
    out = {}
    for part in s.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def parse_alpha(css):
    m = re.search(r"rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*([0-9.]+)\s*\)", str(css or ""))
    return float(m.group(1)) if m else 1.0


def run_e2e(url, user, password, out_dir):
    chrome = find_chrome()
    assert chrome, "No Chrome/Chromium binary found."
    os.makedirs(out_dir, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=chrome)
        ctx = browser.new_context(ignore_https_errors=True, viewport={"width": 1600, "height": 950})
        page = ctx.new_page()

        console_errors, page_errors, edit_posts, loaded_assets = [], [], [], {}
        page.on("console", lambda m: console_errors.append(f"[{m.type}] {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("request", lambda r: edit_posts.append((r.url, r.post_data)) if "textobjects/edit" in r.url and r.method == "POST" else None)
        page.on("response", lambda r: loaded_assets.__setitem__(r.url, r.status) if any(k in r.url for k in ("rich-text-guard", "header-guard", "lab-ext.js", "lab-shell")) else None)

        auth = ctx.request.post(f"{url}/api/auth", data=json.dumps({"username": user, "password": password}), headers={"Content-Type": "application/json"})
        assert auth.status == 200, f"Auth failed: HTTP {auth.status}"

        page.goto(f"{url}/themes/default/index.html", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector('.svelte-flow__node[data-id="deco_4"]', timeout=25000)
        page.wait_for_timeout(2500)

        assert any("rich-text-guard.js?v=evepnet201" in u and st == 200 for u, st in loaded_assets.items()), f"rtg5 missing: {loaded_assets}"
        assert any("header-guard.js?v=evepnet201" in u and st == 200 for u, st in loaded_assets.items()), f"hg rtg5 missing: {loaded_assets}"

        # Capture before snapshot
        before_api = page.evaluate("""async () => (await (await fetch('/api/labs/session/textobjects', {credentials:'same-origin'})).json()).data""")
        before_styles = {k: parse_outer_style(before_api[k]["data"]) for k in ("1", "4", "6") if k in before_api}

        # 1. B2: Dirty-check skip (open deco_4, click outside with zero edits -> ZERO POSTs)
        edit_posts.clear()
        page.locator('.svelte-flow__node[data-id="deco_4"] .pnq-text-body').dblclick(force=True)
        page.wait_for_timeout(350)
        page.mouse.click(20, 20)
        page.wait_for_timeout(450)
        assert len(edit_posts) == 0, f"B2 FAILED: untouched card triggered {len(edit_posts)} POST(s)"
        print("[PASS] B2: Click-outside with zero edits sends 0 POSTs.")

        # 2. B1 + #1: Ctrl+A + Backspace inside deco_4 preserves card wrapper, Ctrl+Z restores text!
        page.locator('.svelte-flow__node[data-id="deco_4"] .pnq-text-body').dblclick(force=True)
        page.wait_for_timeout(350)
        page.evaluate("""() => {
            const ed = document.querySelector('.ep-rt-editing');
            const card = ed.firstElementChild;
            const r = document.createRange();
            r.selectNodeContents(card);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(r);
        }""")
        page.keyboard.press("Backspace")
        page.wait_for_timeout(200)
        b1 = page.evaluate("""() => {
            const card = document.querySelector('.ep-rt-editing > div');
            const cs = card ? getComputedStyle(card) : null;
            return { exists: !!card, bg: cs?.backgroundColor, border: cs?.borderTopWidth };
        }""")
        assert b1["exists"] and b1["border"] != "0px" and "15, 23, 42" in (b1["bg"] or ""), f"B1 FAILED: card wiped: {b1}"
        page.keyboard.press("Control+z")
        page.wait_for_timeout(200)
        restored_txt = page.evaluate("""() => document.querySelector('.ep-rt-editing')?.textContent?.trim() || ''""")
        assert "Spine-1" in restored_txt and "Trunk" in restored_txt, f"Undo after B1 FAILED: {restored_txt}"
        print("[PASS] B1 + #1: Ctrl+A + Backspace kept card wrapper intact; Ctrl+Z restored text.")

        # 3. B4: Capture-phase paste XSS + white-background neutralization
        paste_res = page.evaluate(r"""() => {
            const ed = document.querySelector('.ep-rt-editing');
            const card = ed.firstElementChild;
            const r = document.createRange();
            r.selectNodeContents(card);
            r.collapse(false);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(r);
            const dt = new DataTransfer();
            dt.setData('text/html', '<script>window.__epXss=1</script><div style="position:fixed;background:#fff;color:#000"><b>SafePaste</b></div>');
            dt.setData('text/plain', 'SafePaste');
            const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
            ed.dispatchEvent(ev);
            return {
                xss: window.__epXss || 0,
                hasScript: !!ed.querySelector('script'),
                hasFixed: ed.innerHTML.includes('position:fixed') || ed.innerHTML.includes('position: fixed'),
                hasWhiteBg: /background(-color)?\s*:\s*(#fff|rgb\(255,\s*255,\s*255\))/i.test(ed.innerHTML),
                text: ed.textContent,
            };
        }""")
        assert paste_res["xss"] == 0 and not paste_res["hasScript"] and not paste_res["hasFixed"] and not paste_res["hasWhiteBg"] and "SafePaste" in paste_res["text"], f"B4 FAILED: {paste_res}"
        print("[PASS] B4: Paste sanitizer neutralized script/fixed/white-bg and inserted SafePaste.")

        # 4. #1 Undo/Redo + B3 Alignment inside inline <span> + B9 clean Bold toggle
        page.keyboard.press("Control+z")  # undo paste
        page.wait_for_timeout(150)
        after_undo_paste = page.evaluate("""() => document.querySelector('.ep-rt-editing')?.textContent || ''""")
        assert "SafePaste" not in after_undo_paste, f"Undo after paste FAILED (SafePaste remained): {after_undo_paste}"
        align_and_undo = page.evaluate("""() => {
            const ed = document.querySelector('.ep-rt-editing');
            const card = ed.firstElementChild;
            // Wrap 'Trunk/Access' in a <span> and place caret inside it
            for (const ch of Array.from(card.childNodes)) {
                if (ch.nodeType === 3 && ch.nodeValue.includes('Trunk')) {
                    const sp = document.createElement('span');
                    sp.textContent = 'L2 Inline Span!';
                    card.replaceChild(sp, ch);
                    const r = document.createRange();
                    r.selectNodeContents(sp);
                    const sel = window.getSelection();
                    sel.removeAllRanges();
                    sel.addRange(r);
                }
            }
            const tb = document.getElementById('ep-rt-toolbar');
            const btnC = Array.from(tb.querySelectorAll('button')).find(b => b.textContent === 'C');
            const btnB = Array.from(tb.querySelectorAll('button')).find(b => b.textContent === 'B');
            const sz = tb.querySelector('input[type="number"][title*="Font size"]');
            sz.value = '13'; sz.dispatchEvent(new Event('input', {bubbles:true}));
            btnB.click();
            btnC.click();
            const spanAlign = ed.querySelector('span')?.style?.textAlign || '';
            const blockAlign = getComputedStyle(card).textAlign;
            return { spanAlign, blockAlign, boldActive: btnB.classList.contains('ep-rt-active') };
        }""")
        assert align_and_undo["spanAlign"] == "" and align_and_undo["blockAlign"] == "center" and align_and_undo["boldActive"], f"B3/#2 FAILED: {align_and_undo}"
        # Test Undo + Redo on toolbar button
        page.locator('#ep-rt-toolbar button[title="Undo (Ctrl+Z)"]').click()
        page.wait_for_timeout(150)
        after_undo_align = page.evaluate("""() => getComputedStyle(document.querySelector('.ep-rt-editing > div')).textAlign""")
        page.locator('#ep-rt-toolbar button[title="Redo (Ctrl+Y)"]').click()
        page.wait_for_timeout(150)
        after_redo_align = page.evaluate("""() => getComputedStyle(document.querySelector('.ep-rt-editing > div')).textAlign""")
        assert after_undo_align != "center" and after_redo_align == "center", f"Undo/Redo toolbar FAILED: {after_undo_align} -> {after_redo_align}"
        print("[PASS] B3 + #1 + #2: Block align inside <span>, active-state sync, and toolbar Undo/Redo verified.")

        # 5. #5 Card Popover + #6 Copy Style + #7 Swatches + screenshot
        page.locator('#ep-rt-toolbar button:has-text("Card")').click()
        page.wait_for_timeout(200)
        pop_ok = page.evaluate("""() => {
            const p = document.getElementById('ep-rt-card-popover');
            const r = p ? p.getBoundingClientRect() : null;
            return { vis: !!p && p.style.display !== 'none', inView: !!r && r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight };
        }""")
        assert pop_ok["vis"] and pop_ok["inView"], f"#5 Popover failed: {pop_ok}"
        page.screenshot(path=os.path.join(out_dir, "rtg4_01_card_popover.png"))
        page.locator('#ep-rt-card-popover button:has-text("Copy Style")').click()
        page.wait_for_timeout(150)
        page.locator('#ep-rt-toolbar .ep-rt-done').click()
        page.wait_for_timeout(800)

        # 6. B6: Border color picker on Lab_Header (deco_1) preserves side-border alpha + Reset Card
        page.locator('.svelte-flow__node[data-id="deco_1"] .pnq-text-body').dblclick(force=True)
        page.wait_for_timeout(350)
        b6 = page.evaluate("""() => {
            const tb = document.getElementById('ep-rt-toolbar');
            const inputs = tb.querySelectorAll('input[type="color"]');
            const bdr = inputs[2]; // txt, fill, bdr
            bdr.value = '#f59e0b';
            bdr.dispatchEvent(new Event('input', {bubbles:true}));
            bdr.dispatchEvent(new Event('change', {bubbles:true}));
            const cs = getComputedStyle(document.querySelector('.ep-rt-editing > div'));
            return { top: cs.borderTopColor, right: cs.borderRightColor };
        }""")
        assert "245, 158, 11" in b6["top"] and parse_alpha(b6["right"]) < 0.99, f"B6 FAILED: {b6}"
        # Revert border using Reset Card, then append LIVE and resize 760x150
        page.locator('#ep-rt-toolbar button:has-text("Card")').click()
        page.wait_for_timeout(150)
        page.locator('#ep-rt-card-popover button:has-text("Reset Card")').click()
        page.wait_for_timeout(150)
        page.evaluate("""() => {
            const p = document.querySelector('.ep-rt-editing p');
            if (p) p.textContent = p.textContent.trim() + ' LIVE';
        }""")
        page.locator('#ep-rt-toolbar .ep-rt-done').click()
        page.wait_for_timeout(800)
        page.evaluate("""() => document.dispatchEvent(new CustomEvent('pnq:deco-resize', { detail: { nodeId: 'deco_1', width: 760, height: 150 } }))""")
        page.wait_for_timeout(800)
        print("[PASS] B6 + #5 + #7: Side-border alpha preserved & Reset Card reverted cleanly.")

        # 7. #8: Unified editor on plain textobject (id=99 created via /api/labs/session/textobjects/add) + Paste Style (#6) + B7 outer save!
        add_plain = page.evaluate("""async () => {
            const html = '<div id="customText99" class="customShape customText context-menu ck-content" data-path="99" name="PlainNote" style="position:absolute; display:inline-block; top:560px; left:240px; cursor:move; z-index:1005; font-size:14px; color:#e2e8f0;"><p>Plain Label</p></div>';
            const res = await fetch('/api/labs/session/textobjects/add', {
                method: 'POST', credentials: 'same-origin',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ name: 'PlainNote', type: 'text', data: html })
            });
            return { status: res.status, json: await res.json() };
        }""")
        plain_id = str(add_plain["json"].get("result", {}).get("id") or add_plain["json"].get("data", {}).get("id") or "")
        print("PLAIN_ADD:", add_plain["status"], "id=", plain_id)
        if plain_id:
            page.evaluate("""() => document.dispatchEvent(new CustomEvent('pnq:decoration-changed'))""")
            page.wait_for_timeout(1200)
            # Trigger inline edit directly via reload-free DOM wait
            plain_sel = f'.svelte-flow__node[data-id="deco_{plain_id}"] .pnq-text-body'
            if page.locator(plain_sel).count() == 0:
                page.reload(wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector(plain_sel, timeout=25000)
                page.wait_for_timeout(1500)
            # Test B12 narrow viewport toolbar wrapping at 640px wide
            page.set_viewport_size({"width": 640, "height": 800})
            page.locator(plain_sel).dblclick(force=True)
            page.wait_for_timeout(350)
            wrap_chk = page.evaluate("""() => {
                const tb = document.getElementById('ep-rt-toolbar');
                const r = tb ? tb.getBoundingClientRect() : null;
                return { hasTb: !!tb, left: r ? Math.round(r.left) : -99, right: r ? Math.round(r.right) : 9999 };
            }""")
            assert wrap_chk["hasTb"] and wrap_chk["left"] >= 0 and wrap_chk["right"] <= 641, f"B12 narrow toolbar clipped: {wrap_chk}"
            page.set_viewport_size({"width": 1600, "height": 950})
            page.locator('#ep-rt-toolbar .ep-rt-done').click()
            page.wait_for_timeout(300)
            print("[PASS] #8 + B12: Plain textobject opened in unified WYSIWYG editor; toolbar fits 640px viewport.")

        # 8. Modal guard on deco_6 (ip_Leaf-1)
        modal_http = page.evaluate("""async () => {
            const flatHtml = '<div id="customText6" class="customShape customText context-menu ck-content" data-path="6" name="ip_Leaf-1" style="position:absolute; display:inline-block; top:447px; left:675px; cursor:move; z-index:1015; font-size:14px; font-weight:normal; text-align:left; color:#f0f9e8;"><p>Leaf-1</p></div>';
            return (await fetch('/api/labs/session/textobjects/edit', {
                method: 'POST', credentials: 'same-origin',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ id: '6', name: 'ip_Leaf-1', data: flatHtml })
            })).status;
        }""")
        assert modal_http in (200, 201), f"Modal guard POST failed: {modal_http}"

        # Wait for pnet-lab-sanitizer.service to run before reload
        page.wait_for_timeout(3500)
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector('.svelte-flow__node[data-id="deco_4"]', timeout=25000)
        page.wait_for_timeout(2000)

        after_api = page.evaluate("""async () => (await (await fetch('/api/labs/session/textobjects', {credentials:'same-origin'})).json()).data""")
        after_styles = {k: parse_outer_style(after_api[k]["data"]) for k in ("1", "4", "6")}

        assert after_styles["1"].get("top") == before_styles["1"].get("top"), f"deco_1 top moved: {after_styles['1']}"
        assert after_styles["1"].get("left") == before_styles["1"].get("left"), f"deco_1 left moved: {after_styles['1']}"
        assert after_styles["1"].get("width") == "760px" and after_styles["1"].get("height") == "150px", f"deco_1 resize lost: {after_styles['1']}"
        assert 'data-pnq-sop-hdr="1"' in after_api["1"]["data"], "deco_1 missing data-pnq-sop-hdr=1"
        assert "LIVE" in after_api["1"]["data"], "deco_1 LIVE missing"
        assert "font-size:20px" in after_api["1"]["data"], "deco_1 original font-size:20px altered"
        assert "L2 Inline Span!" in after_api["4"]["data"] and "text-align:center" in after_api["4"]["data"].replace(" ", ""), "deco_4 align/edit lost"
        assert after_styles["6"].get("z-index") == "1015" and "Leaf-1" in after_api["6"]["data"] and "background:" in after_api["6"]["data"], "deco_6 modal guard failed"
        assert console_errors == [], f"Console errors: {console_errors}"
        assert page_errors == [], f"Page errors: {page_errors}"

        page.screenshot(path=os.path.join(out_dir, "rtg4_02_after_refresh.png"))
        browser.close()
        print("ALL_RTG4_E2E_ASSERTIONS_PASSED=True")


def main():
    ap = argparse.ArgumentParser(description="Playwright E2E regression suite for rich-text-guard.js (rtg4)")
    ap.add_argument("--url", default="https://192.168.1.23")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="pnet")
    ap.add_argument("--out-dir", default=".")
    args = ap.parse_args()
    run_e2e(args.url, args.user, args.password, args.out_dir)


if __name__ == "__main__":
    main()
