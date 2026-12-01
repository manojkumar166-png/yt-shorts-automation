"""Use Meta AI's public guest web interface; no API keys, cookies, stealth, or login."""
import json
import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path("meta_ai_output")
OUT.mkdir(exist_ok=True)
LOGIN_MARKERS = ("log in to continue", "log in or sign up", "sign in to continue",
                 "create an account", "verify you're human", "captcha", "unusual activity")


def body_text(page):
    try:
        return page.locator("body").inner_text(timeout=10000)
    except Exception:
        return ""


def save_diagnostics(page, reason):
    """Save enough page state to diagnose UI changes; never save cookies or storage."""
    OUT.mkdir(exist_ok=True)
    try:
        (OUT / "meta_ai_debug.txt").write_text(
            f"Reason: {reason}\nURL: {page.url}\nTitle: {page.title()}\n\n"
            + body_text(page)[:30000], encoding="utf-8")
        page.screenshot(path=str(OUT / "meta_ai_debug.png"), full_page=True)
    except Exception as exc:
        print(f"Could not save page diagnostics: {exc}")


def composer_for(page):
    for selector in ('textarea', '[contenteditable="true"]', '[role="textbox"]', 'input[type="text"]'):
        loc = page.locator(selector)
        for i in range(min(loc.count(), 8)):
            item = loc.nth(i)
            try:
                if item.is_visible() and item.is_enabled():
                    return item
            except Exception:
                pass
    return None


def ask(page, prompt, timeout=180):
    composer = composer_for(page)
    if composer is None:
        text = body_text(page).lower()
        if any(marker in text for marker in LOGIN_MARKERS):
            save_diagnostics(page, "Login or human-verification wall")
            raise RuntimeError("Meta AI requires login or human verification. Stopping without bypass.")
        save_diagnostics(page, "Message box not found")
        raise RuntimeError("Could not locate Meta AI's message box; diagnostics were saved.")

    before = body_text(page)
    composer.click()
    composer.fill(prompt)
    composer.press("Enter")
    deadline = time.time() + timeout
    last_candidate, stable_since = "", None

    while time.time() < deadline:
        text = body_text(page)
        low = text.lower()
        if any(marker in low for marker in LOGIN_MARKERS):
            save_diagnostics(page, "Login or human-verification wall after submission")
            raise RuntimeError("Meta AI requested login or human verification. No bypass will be attempted.")

        # Preferred path: Meta AI echoes the submitted prompt in the conversation.
        pos = text.rfind(prompt)
        candidate = text[pos + len(prompt):].strip() if pos >= 0 else ""

        # Fallback: if the UI does not echo the exact prompt, use newly appended
        # page text after the pre-submit snapshot. Diagnostics help refine this
        # further if Meta changes its conversation layout.
        if len(candidate) < 100 and text.startswith(before):
            candidate = text[len(before):].strip()

        if len(candidate) > 100:
            if candidate == last_candidate:
                stable_since = stable_since or time.time()
                if time.time() - stable_since >= 8:
                    return candidate
            else:
                last_candidate, stable_since = candidate, None
        time.sleep(2)

    save_diagnostics(page, "No stable readable response detected before timeout")
    excerpt = body_text(page)[-5000:]
    print("Last visible page text (tail):\n" + excerpt)
    raise TimeoutError("Meta AI did not return a detectable stable answer. Page diagnostics were saved.")


def main():
    topic = os.environ["TOPIC"].strip()
    if not topic:
        raise ValueError("TOPIC is required")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1365, "height": 900})
        try:
            print("Opening Meta AI in a fresh logged-out browser session.")
            page.goto("https://www.meta.ai/", wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(6000)
            if any(m in body_text(page).lower() for m in LOGIN_MARKERS):
                save_diagnostics(page, "Login or human-verification wall on initial load")
                raise RuntimeError("Meta AI requires login or human verification in this session.")
            answer = ask(page, topic)
            (OUT / "meta_ai_original_answer.md").write_text(
                f"# Meta AI original answer\n\n**Topic:** {topic}\n\n{answer}\n", encoding="utf-8")
            (OUT / "meta_ai_response.json").write_text(
                json.dumps({"topic": topic, "answer": answer, "source": "Meta AI guest website"},
                           indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            followup = (
                "Using only the answer you just gave to my previous question, rewrite it as an engaging "
                "YouTube Shorts narration script of about 145-175 spoken words (60-70 seconds). "
                "Preserve factual meaning. Do not invent facts, numbers, or sources. Be conversational. "
                "Return a title, narration, and short closing call to action. Flag claims needing verification. "
                "No camera directions. Topic: " + topic
            )
            script = ask(page, followup)
            (OUT / "youtube_shorts_script.md").write_text(
                f"# YouTube Shorts script: {topic}\n\n{script}\n", encoding="utf-8")
            print("Saved original Meta AI answer and Shorts script.")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
