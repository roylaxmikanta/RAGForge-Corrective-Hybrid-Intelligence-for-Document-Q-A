"""Browser smoke test. Uses synthetic PDFs and a clean Chromium profile."""
import json
import os
from urllib.parse import urlsplit
import re
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright, expect
from sample_pdf import pdf

SITE = sys.argv[1].rstrip("/") + "/"
PUBLIC = SITE.startswith("https:")
QUESTION = "What is the harbor access code in the document?"
CODE = re.compile(r"MAPLE[-\u2010-\u2014]729")
OUTPUT = Path(".ragforge")
OUTPUT.mkdir(exist_ok=True)


def visit(page, url, selector):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_function("""() => document.title.includes('RAGForge') ||
        document.body.innerText.includes('Visit Site')""")
    if page.get_by_text("Visit Site", exact=True).count():
        page.get_by_text("Visit Site", exact=True).first.click()
        page.wait_for_function("!document.title.includes('ERR_NGROK_6024')")
    page.locator(selector).first.wait_for(timeout=30000)


def exercise(browser, mobile):
    label = ("public" if PUBLIC else "local") + ("-phone" if mobile else "-desktop")
    ctx = browser.new_context(viewport={"width": 390 if mobile else 1440, "height": 844 if mobile else 900},
                              is_mobile=mobile, has_touch=mobile)
    page = ctx.new_page()
    # Chromium doesn't retain SSE response bodies for Network.getResponseBody.
    # Read an independent copy of the real stream alongside the application's reader.
    page.add_init_script("""{
        const original = window.fetch;
        window.fetch = async (...args) => {
            const res = await original(...args);
            if (res.url.endsWith('/ask')) window.answerStream = res.clone().text();
            return res;
        };
    }""")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(30000)
    try:
        visit(page, SITE + ("mobile" if mobile else ""), "#signIn")
        assert not page.locator("#chatForm").count()
        page.screenshot(path=str(OUTPUT / (label + "-login.png")))
        expect(page.locator("#captcha")).to_be_visible()
        expect(page.locator("#signIn")).to_be_enabled()
        assert page.locator("#challengeImage").evaluate("node => node.naturalWidth > 0")
        if mobile:
            page.wait_for_function("() => !!navigator.serviceWorker.controller")
            assert page.evaluate("document.featurePolicy.allowsFeature('microphone')")
            cdp = ctx.new_cdp_session(page)
            cdp.send("Page.enable")
            assert not cdp.send("Page.getAppManifest")["errors"]
            assert not cdp.send("Page.getInstallabilityErrors")["installabilityErrors"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if PUBLIC:
            page.locator("#registerTab").click()
            expect(page.locator("#signIn")).to_have_text("Create account")
            assert not page.locator('a[href*="huggingface.co"]').count()
            print(label, "PASS sign in, create account and CAPTCHA", flush=True)
            return

        assert urlsplit(SITE).hostname == "127.0.0.1"
        email = "qa-" + os.urandom(6).hex() + "@example.org"
        def submit_form():
            page.locator("#email").fill(email)
            page.locator("#password").fill("Local synthetic user phrase")
            page.locator("#captcha").fill("452813")
            page.locator("#signIn").click()
        page.locator("#registerTab").click()
        for control in ("#adult","#terms","#processing"):
            page.locator(control).check()
        submit_form()
        expect(page.locator("#newCode")).to_be_visible()
        assert len(page.locator("#newCode").input_value()) >= 26
        page.locator("#continueBtn").click()
        expect(page.locator("#accountEmail")).to_have_text(email)

        if mobile:
            assert page.url.endswith("/mobile")
            expect(page.locator(".mobile-dock")).to_be_visible()
            assert page.locator("link[rel=manifest]").count() == 1
        expect(page.locator("#emptyDrop")).to_be_visible()
        expect(page.locator("#chatInput")).to_be_disabled()
        expect(page.locator("#themeBtn")).to_be_visible()
        page.locator("#themeBtn").click()
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        page.locator("#themeBtn").click()
        if mobile:
            page.locator("#expandBtn").click()
            page.locator("#newChatBtn").click()
        page.locator("#emptyDrop").click()
        page.locator("#fileInput").set_input_files([
            {"name": "harbor.pdf", "mimeType": "application/pdf",
             "buffer": pdf("The harbor access code is MAPLE-729. The ferry departs at noon.")},
            {"name": "station.pdf", "mimeType": "application/pdf",
             "buffer": pdf("The station opens at six. The station manager inspects the platform.")},
        ])
        expect(page.locator("#docChip")).to_contain_text("2 documents", timeout=120000)
        expect(page.locator("#chatInput")).to_be_enabled()
        page.locator("#chatInput").fill(QUESTION)
        with page.expect_response(lambda r: r.url.endswith("/ask"), timeout=180000) as response:
            page.locator("#sendBtn").click()
        res = response.value
        assert "text/event-stream" in res.headers.get("content-type", ""), res.status
        page.wait_for_function("window.answerStream !== undefined")
        stream = page.evaluate("window.answerStream")
        events = [json.loads(s[5:]) for s in stream.splitlines() if s.startswith("data:")]
        assert events[-1]["type"] == "done", events[-1].get("message")
        assert sum(e["type"] == "token" for e in events) >= 1
        result = next(e for e in events if e["type"] == "result")
        assert result["route"] == "documents" and [s["file_name"] for s in result["sources"]] == ["harbor.pdf"]
        expect(page.locator(".msg-content").last).to_contain_text(CODE)
        expect(page.locator("#chatInput")).to_be_enabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(OUTPUT / (label + ".png")))
        print(label, "answer", ascii(page.locator(".msg-content").last.inner_text()), "events", len(events), flush=True)
        if not mobile:
            with page.expect_response(lambda r: r.url.endswith("/ask"), timeout=180000):
                page.locator(".regen").click()
            expect(page.locator("#chatInput")).to_be_enabled(timeout=180000)
            expect(page.locator(".msg-content").last).to_contain_text(CODE)
            page.locator(".thumbs.up").click()
            expect(page.locator(".thumbs.up")).to_have_class(re.compile("active"))
            page.locator(".thumbs.down").click()
            expect(page.locator(".thumbs.down")).to_have_class(re.compile("active"))
            page.locator("#searchRow").click()
            page.locator("#searchInput").fill("unmatched-query")
            expect(page.locator(".chat-item")).to_have_count(0)
            page.locator("#searchInput").fill("MAPLE")
            expect(page.locator(".chat-item")).to_have_count(1)
            page.locator("#searchClear").click()
            print(label, "PASS regeneration, feedback, history search", flush=True)
        page.locator("#inspectorBtn").click()
        expect(page.locator("#inspectorBody")).to_contain_text("documents")
        page.locator("#inspectorClose").click()
        assert page.evaluate("!localStorage.getItem('rf2_chats')")
        if mobile:
            page.locator("#expandBtn").click()
        page.locator("#logout").click()
        expect(page.locator("#signIn")).to_be_visible()
        submit_form()
        expect(page.locator(".msg-content").last).to_contain_text(CODE)
        page.reload()
        expect(page.locator(".msg-content").last).to_contain_text(CODE)
        page.locator("#docChip").click()
        page.locator(".pp-del").last.click()
        page.locator("#modalConfirm").click()
        expect(page.locator("#docChip")).to_contain_text("1 document")
        if page.locator("#docPopover").is_visible():
            page.locator("#docChip").click()
        if mobile:
            page.locator("#expandBtn").click()
        page.locator(".chat-item").first.hover()
        page.locator(".ci-menu-btn").first.click()
        page.locator('[data-act="rename"]').click()
        page.locator(".ci-title-input").fill("Browser check")
        page.locator(".ci-title-input").press("Enter")
        expect(page.locator(".ci-title").first).to_contain_text("Browser check")
        page.locator(".ci-menu-btn").first.click()
        page.locator('[data-act="pin"]').click()
        page.locator(".ci-menu-btn").first.click()
        page.locator('[data-act="delete"]').click()
        page.locator("#modalConfirm").click()
        expect(page.locator(".chat-item")).to_have_count(0)
        assert not errors, errors
        print(label, "PASS theme, multi-PDF, SSE, citations, inspector, reload, delete, rename, pin", flush=True)
    except Exception:
        print("browser errors", errors, "page", page.title())
        if page.locator("body").count():
            print(ascii(page.locator("body").inner_text()[:420]))
            page.screenshot(path=str(OUTPUT / (label + "-failure.png")))
        raise
    finally:
        ctx.close()


if __name__ == "__main__":
    with sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True, executable_path=os.getenv("CHROMIUM_PATH"))
        for phone in (False, True):
            exercise(browser, phone)
        browser.close()
