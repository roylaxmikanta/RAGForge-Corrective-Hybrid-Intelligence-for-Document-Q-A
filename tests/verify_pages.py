"""Check real pages in Chromium. Uses a disposable account on the loopback fixture only."""
from pathlib import Path
import os, sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

site = sys.argv[1].rstrip("/")
out = Path(".ragforge")
local = urlsplit(site).hostname == "127.0.0.1"
axe = out / "accessibility/node_modules/axe-core/axe.min.js"
pages = ["", "/mobile", "/privacy", "/terms", "/refunds", "/cookies", "/licenses", "/about", "/delete-account", "/not-a-page"]
errors = []
violations = set()
screened = set()
links = set()

def visible_page(label, full=False):
    page.wait_for_timeout(100)
    overflow = page.evaluate("""() => {
        const nodes = [...document.querySelectorAll('body,html,.login-card,.challenge,main,.main,.composer,.chat-scroll,.policy-layout,.storage-notice,.mobile-dock,.modal,dialog[open],.topbar')];
        return nodes.filter(n => n.clientWidth && n.scrollWidth > n.clientWidth + 1).map(n => [n.className || n.tagName,n.scrollWidth, n.clientWidth]);
    }""")
    if overflow: errors.append((label,"overflow",overflow))
    if overflow: print(label, overflow,flush=True)
    if full:
        page.screenshot(path=str(out / ("check-"+label+".png")),full_page=True)
    if axe.is_file() and full:
        report=page.evaluate("""async () => {
          const r=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}});
          return r.violations.map(v=>[v.id,v.nodes.slice(0,6).map(n=>n.target.join(' '))]);}""")
        if report: print(label, report, flush=True)
        for violation, selectors in report:
            for sel in selectors: violations.add((violation,sel))
        screened.add(label)
    for target in page.locator('a[href^="#"]').evaluate_all("els=>els.map(e=>e.hash)"):
        if not target or page.locator(target).count() != 1:
            errors.append(("fragment", label, target))
    links.update(page.locator("a[href],link[rel=icon],link[rel=manifest],link[rel=stylesheet],script[src]").evaluate_all("""els=>els.filter(e=>!e.getAttribute('href')?.startsWith('#')).map(e=>e.href||e.src)"""))

with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True, executable_path=os.environ.get("CHROMIUM_PATH"))
    ctx=browser.new_context(viewport={"width":320,"height":640}, is_mobile=True,has_touch=True)
    if axe.is_file():
        ctx.add_init_script(path=axe)
    page=ctx.new_page()
    page.set_default_timeout(12000)
    page.on("request", lambda r: errors.append(("offsite request",urlsplit(r.url).netloc))
            if r.url.startswith(("http://","https://")) and urlsplit(r.url).netloc != urlsplit(site).netloc else None)
    page.on("pageerror", lambda exc: errors.append(("script",str(exc))))
    page.on("response", lambda r: errors.append(("asset",r.status,r.url)) if r.status>=400 and "/not-a-page" not in r.url and r.request.resource_type!='fetch' else None)
    for w in ([320,1280] if not local else [320,375,768,1280]):
        page.set_viewport_size({"width":w,"height":740})
        for route in pages:
            r=page.goto(site+route, timeout=65000)
            assert r.status==(404 if route=="/not-a-page" else 200),(route,r.status)
            assert 'RAGForge' in page.title()
            assert page.locator("meta[name=description]").get_attribute('content')
            assert page.locator("link[rel=icon]").count()
            if route == "/mobile":
                page.locator("#registerTab").click()
            if w==320 and route=="/privacy":
                page.locator(".menu-toggle").click()
                expect(page.locator("#pageNav")).to_be_visible()
                page.keyboard.press("Escape")
                expect(page.locator("#pageNav")).to_be_hidden()
            visible_page(str(w)+(route[1:] or "login"), w==320 or (w==1280 and route in ("","/privacy")))
        print("pages",w,"checked",flush=True)
    for link in sorted(links):
        if link.startswith(site+"/"):
            resp=ctx.request.get(link.split("#")[0],timeout=40000)
            if not resp.ok: errors.append(("link",link,resp.status))
    print("Checked links",len(links),flush=True)
    page.set_viewport_size({"width":360,"height":780})
    page.goto(site+'/mobile')
    assert page.evaluate("localStorage.length===0")
    page.locator('button[value="essential"]').click()
    assert page.evaluate("Object.keys(localStorage)")==["rf_storage_v1"]
    page.locator(".menu-toggle").click()
    page.locator("#pageNav [data-storage]").click()
    page.locator('button[value="remember"]').click()
    if page.locator("#pageNav").is_visible():
        page.locator(".menu-toggle").click()
    if local:
        email=os.urandom(8).hex()+"@example.org"
        password="Local disposable password"
        page.locator("#registerTab").click()
        page.locator("#email").fill(email)
        page.locator("#password").fill(password)
        page.locator("#captcha").fill("452813")
        page.locator("#signIn").click()
        expect(page.locator("#adult")).to_be_focused()
        for name in ["adult","terms","processing"]:page.locator("#"+name).check()
        page.locator("#signIn").click()
        expect(page.locator("#newCode")).to_be_visible()
        visible_page("recovery",True)
        page.locator("#continueBtn").click()
        expect(page.locator("#emptyDrop")).to_be_visible()
        for w in [320,360,420,768,960,1280]:
            page.set_viewport_size({"width":w,"height":740})
            page.wait_for_timeout(250)
            visible_page(str(w)+"workspace", w in (320,1280))
        page.set_viewport_size({"width":360,"height":740})
        page.locator("#themeBtn").click()
        assert page.evaluate("localStorage.getItem('rf2_theme')")=='"light"'
        visible_page("light",True)
        page.locator("#expandBtn").focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(280)
        expect(page.locator("#collapseBtn")).to_be_focused()
        visible_page("menu",True)
        page.locator("#openPrivacy").click()
        visible_page("settings",True)
        page.locator("#privacyDialog [data-storage]").click()
        page.locator('button[value="essential"]').click(timeout=3500)
        assert page.evaluate("localStorage.getItem('rf2_theme')") is None
        page.keyboard.press("Escape")
        from sample_pdf import pdf
        page.set_viewport_size({"width":320,"height":700})
        page.locator("#emptyDrop").focus()
        with page.expect_file_chooser() as chooser:
            page.keyboard.press("Enter")
        chooser.value.set_files({"name":"research_notes_"+"r"*133+".pdf","mimeType":"application/pdf",
                                 "buffer":pdf("The library opens every day at 9. " + "z"*170)})
        expect(page.locator("#chatInput")).to_be_enabled(timeout=30000)
        page.locator("#chatInput").fill("When does the library open?")
        page.locator("#chatInput").press("Enter")
        expect(page.locator(".cite-chip")).to_be_visible(timeout=30000)
        page.locator(".cite-chip").press("Enter")
        expect(page.locator(".cite-pop")).to_be_visible()
        visible_page("citation-long",True)
        page.locator("#inspectorBtn").press("Enter")
        expect(page.locator("#inspectorClose")).to_be_focused()
        page.wait_for_timeout(270)
        visible_page("inspector",True)
        page.keyboard.press("Escape")
        expect(page.locator("#inspectorBtn")).to_be_focused()
        page.locator("#docChip").press("Enter")
        page.locator(".pp-del").press("Enter")
        expect(page.locator("#modalCancel")).to_be_focused()
        visible_page("confirm",True)
        page.keyboard.press("Escape")
        expect(page.locator("#modal")).not_to_be_visible()
        page.keyboard.press("Escape")
        page.locator("#themeBtn").press("Enter")
        visible_page("answer-dark",True)
        page.set_viewport_size({"width":740,"height":320})
        page.wait_for_timeout(300)
        visible_page("landscape",True)
        page.goto(site+"/delete-account")
        page.locator("#email").fill(email)
        page.locator("#password").fill(password)
        page.locator("#confirmDelete").check()
        page.locator("#captcha").fill("452813")
        page.locator("#signIn").click()
        expect(page.locator("#authTitle")).to_have_text("Account deleted")
        assert ctx.request.get(site+'/api/history').status==401
        print("Consent, menu, keyboard, storage withdrawal and account deletion PASS",flush=True)
    print("axe pages",len(screened),"issues",sorted(violations), "errors", errors,flush=True)
    browser.close()
    assert not errors and not violations
