"""Regression checks for tab stability, account access and answer switching on the local fixture."""
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

site = sys.argv[1].rstrip("/")
assert urlsplit(site).hostname == "127.0.0.1"
errors = []
email = uuid4().hex + "@example.org"
password = "Disposable account test only"
output = Path(".ragforge")
output.mkdir(exist_ok=True)


def snapshot(selector):
    return page.evaluate("""selector => {
        window.tracked = Array.from(document.querySelectorAll(selector));
        window.boxes = () => tracked.map(n => [n.isConnected, n.offsetTop, n.offsetLeft, n.offsetWidth, n.offsetHeight]);
        return boxes();
    }""", selector)


def assert_stable(before, step):
    after = page.evaluate("boxes()")
    assert before == after, (step, [(a,b) for a,b in zip(before,after) if a!=b])
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def submit(value):
    page.locator("#email").fill(email)
    page.locator("#password").fill(value)
    page.locator("#captcha").fill("452813")
    page.locator("#signIn").click()


def demo_history(route):
    # Only alter a disposable test user's response in this browser.
    response = route.fetch()
    data = response.json()
    doc = dict(doc_id="alpha", name="example.pdf", status="ready")
    data["chats"] = []
    for i in range(2):
        messages = []
        for j in range(5):
            messages.extend([
                dict(id=f"q{j}", role="user", content=f"Question {j} about this PDF"),
                dict(id=f"a{j}", role="assistant", route="documents", content=f"Answer {i}.{j} " + "Text "*(j*55),
                     debug=dict(route="documents", retrieval="Search " + str(j) + "x"*(j*40),
                                timings_ms=dict(total_ms=100+j), chunks_in_index=j+3),
                     sources=[dict(file_name="source.pdf", page=j+1, content=f"Evidence {j} " + "text "*(j*22))] if j else [])
            ])
        data["chats"].append(dict(id=f"chat{i}", title=f"Case {i}", messages=messages, documents=[doc],
                                  status="ready", pinned=False, createdAt=2-i))
    route.fulfill(response=response, json=data)


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), headless=True)
    page = browser.new_page(viewport={"width":1280,"height":840})
    page.set_default_timeout(15000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(site + "/mobile")
    page.locator('button[value="essential"]').click()
    expect(page.locator("#signIn")).to_be_enabled()
    for w in (320, 390, 410, 768, 960, 1280):
        page.set_viewport_size({"width":w,"height":860})
        before = snapshot(".login-card,#authForm,#password,.challenge,#captcha,#signIn")
        challenge = page.locator("#challengeImage").get_attribute("src")
        for label in ("registerTab","loginTab","recoverLink","loginTab"):
            page.locator("#"+label).click()
            assert_stable(before, (w,label))
            assert page.locator("#challengeImage").get_attribute("src") == challenge
    print("PASS stationary account tabs, recovery, CAPTCHA and submit at 6 widths", flush=True)
    page.locator("#revealPassword").click()
    expect(page.locator("#password")).to_have_attribute("type","text")
    submit("Wrong password")
    expect(page.locator("#loginError")).to_contain_text("RAGForge email")
    expect(page.locator("#password")).to_have_attribute("type","password")
    expect(page.locator("#captcha")).to_have_value("")
    assert page.locator("#challengeImage").get_attribute("src") != challenge
    assert_stable(before,"error")
    page.locator("#firstVisit").click()
    for name in ("adult", "terms", "processing"):
        page.locator("#"+name).check()
    submit(password)
    expect(page.locator("#newCode")).to_be_visible()
    page.route("**/api/history", demo_history)
    page.locator("#continueBtn").click()
    expect(page.locator(".msg.assistant")).to_have_count(5)
    page.locator("#inspectorBtn").click()
    expect(page.locator(".review-question")).to_have_count(5)
    page.wait_for_timeout(270)
    for w in (1280, 320, 768):
        page.set_viewport_size({"width":w,"height":840})
        before = snapshot("#review,#inspectDetail,#inspectAnswer,#review table,#review tr,#review td,#traceSources,.review-question")
        for j in (0,4,1,3,2):
            page.locator(".review-question").nth(4-j).click()
            expect(page.locator("#inspectAnswer")).to_contain_text(f"Answer 0.{j}")
            expect(page.locator("#traceTime")).to_have_text(str(100+j)+" ms")
            expect(page.locator("#traceSources")).to_contain_text(f"Evidence {j}" if j else "No passages")
            assert_stable(before, ("inspector",w,j))
        page.screenshot(path=str(output/f"review-{w}.png"))
    page.keyboard.press("Escape")
    page.set_viewport_size({"width":1280,"height":840})
    page.wait_for_timeout(300)
    if not page.locator(".ci-title").first.is_visible() or page.locator("#expandBtn").is_visible():
        page.locator("#expandBtn").click()
    page.wait_for_timeout(240)
    for chat in (0,1):
        page.locator(".ci-title").nth(chat).click()
        expect(page.locator(".msg-content").first).to_contain_text(f"Answer {chat}.0")
    page.evaluate("""() => {
        window.old = [...document.querySelectorAll(".chat-item, .msg, .msg-content")];
        window.cancelled = false;
        window.streamAsk = async (_c,_q,_id,_lang,onEvent) => {
          await new Promise(resolve => window.finishStream=resolve);
          onEvent({type:"token",content:"stale stream"});
          window.cancelled = true;
        };
    }""")
    page.locator(".regen").last.click()
    page.locator(".ci-title").first.click()
    page.evaluate("finishStream()")
    page.wait_for_function("window.cancelled===true")
    assert page.evaluate("old.every(n=>n.isConnected) && !document.body.textContent.includes('stale stream')")
    expect(page.locator(".msg-content").last).to_contain_text("Answer 0.4")
    assert not errors, errors
    print("PASS fixed five-question review and table, preserved nodes and interrupted stream", flush=True)
    page.unroute("**/api/history")
    page.locator("#logout").click()
    expect(page.locator("#signIn")).to_be_visible()
    page.goto(site + "/#setup=local-fixture-reused")
    assert "#" not in page.url
    expect(page.locator("#authTitle")).to_have_text("Restore your chats")
    expect(page.locator("#authModes")).to_be_hidden()
    for name in ("adult","terms","processing"):
        page.locator("#"+name).check()
    submit(password)
    expect(page.locator("#loginError")).to_contain_text("Already set up")
    expect(page.locator("#authModes")).to_be_visible()
    submit(password)
    expect(page.locator("#emptyDrop")).to_be_visible()
    page.goto(site + "/delete-account")
    page.locator("#confirmDelete").check()
    submit(password)
    expect(page.locator("#authTitle")).to_have_text("Account deleted")
    print("PASS incorrect credentials, setup replay guidance, login and cleanup", flush=True)
    browser.close()
