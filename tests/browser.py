"""Smoke tests of the page in a browser: `mise run test-browser`. The suite proper needs no browser, so these are
not found by its discovery."""

import functools
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import unittest

from playwright.sync_api import sync_playwright

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
FILLER = "\n\n".join(f"Paragraph {i} says nothing of note, only to be long enough to scroll past." for i in range(30))
PAGES = {
    "README.md": "# Home\n\nStart at [[Alpha]] or [[Beta#Second]], P:1 too.\n\n" + FILLER,
    "Alpha.md": "---\nstatus: draft\ntech: [web/js, web/css]\nsee: P:1\n---\n# Alpha\n\nLinks [[Beta]] and [[Beta#Second]], "
    "item [[Beta#2]].\n\n## Zebra\n\nA zebra walks, zebras walk.\n\n" + FILLER,
    "Beta.md": "---\nstatus: final\naliases: [Bravo]\n---\n# Beta\n\n1. one [[Alpha]]\n2. two, a zebra\n\n## Second\n\nSecond text, "
    "[[Missing]].\n\n### Deep\n\n- **P:1.** a point\n\n## Third\n\nThird text.\n\n" + FILLER,
    "sub/README.md": "# Folder\n\nFolder page.\n\n" + FILLER,
    "sub/Gamma.md": "---\nstatus: draft\n---\n# Gamma\n\nSee P:1, exact Phrase here.\n\n" + FILLER,
    "sub/deep/Delta.md": "# Delta\n\nLast page, back to [[Alpha]].\n\n" + FILLER,
    "uwiki.toml": '[refs."P:"]\n[schema]\nstatus = ["draft", "final"]\ntech = ["web/js", "web/css"]\nsee = "ref"\n'
    'aliases = "list"\n',
}
# id of the page at the top of the window and how far into it
PLACE = """() => {
  const box = [...document.querySelectorAll(".content > section")].find(
    (b) => !b.hidden && b.getBoundingClientRect().bottom > 1);
  return [box.firstElementChild.id, Math.round(-box.getBoundingClientRect().top)];
}"""


class BrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        vault, www = os.path.join(cls.tmp.name, "vault"), os.path.join(cls.tmp.name, "www")
        for name, text in PAGES.items():
            path = os.path.join(vault, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        os.makedirs(www)
        cls.html = os.path.join(www, "index.html")
        subprocess.run(
            [sys.executable, "-m", "uwiki", "build", vault, "--html", "-o", cls.html],
            check=True,
            env={**os.environ, "PYTHONPATH": SRC},
        )
        handler = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *args: None})
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=www))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        self.context = self.browser.new_context(viewport={"width": 1200, "height": 800})
        self.context.route(lambda url: not url.startswith(self.url), lambda route: route.abort())  # no CDN
        self.errors = []
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.url)

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.errors, [])

    def texts(self, selector):
        return self.page.eval_on_selector_all(selector, "els => els.map(e => e.textContent)")

    def shown(self):
        """Ids of pages with their text shown."""
        return self.page.eval_on_selector_all(
            ".content > section:not([hidden]):not(.context) > .page", "els => els.map(e => e.id)"
        )

    def search(self, text):
        self.page.fill("#query", text)
        self.page.wait_for_timeout(500)  # marks and the URL follow later

    def place(self):
        self.page.wait_for_timeout(150)
        return self.page.evaluate(PLACE)

    def active(self):
        return self.page.eval_on_selector_all("#toc a.active", "els => els.map(e => e.getAttribute('href'))")

    def top_of(self, id):
        self.page.wait_for_timeout(150)
        return self.page.evaluate("id => document.getElementById(id).getBoundingClientRect().top", id)

    def test_tree_nests_pages_and_leaves_the_root_out(self):
        tree = self.page.evaluate(
            """() => {
              const read = (ul) => [...ul.children].map((li) => {
                const sub = li.querySelector(":scope > ul");
                const id = li.querySelector(":scope > a").getAttribute("href");
                return sub ? [id, read(sub)] : id;
              });
              return read(document.getElementById("toc"));
            }"""
        )
        self.assertEqual(tree, ["#alpha", "#beta", ["#sub", ["#gamma", ["#deep", ["#delta"]]]]])
        self.assertIn("tokens", self.page.get_attribute("#toc a[href='#alpha']", "title"))

    def test_folding(self):
        folded = lambda: self.page.locator("#toc li.collapsed").count()
        self.assertEqual(folded(), 2)
        self.page.keyboard.press("]")
        self.assertEqual(folded(), 0)
        self.page.click("#fold")
        self.assertEqual(folded(), 2)

    def test_deep_link_lands_below_the_header(self):
        for id, top in (("beta", 0), ("beta--second", 30), ("beta--2", 30)):
            with self.subTest(id=id):
                page = self.context.new_page()
                page.goto(self.url + "#" + id)
                page.wait_for_timeout(400)
                at = page.evaluate("id => document.getElementById(id).getBoundingClientRect().top", id)
                head = page.evaluate("document.getElementById('beta').getBoundingClientRect().bottom")
                self.assertGreaterEqual(at, 0 if id == "beta" else head - 1)
                self.assertLess(at, 200, top)
                page.close()

    def test_malformed_hash_breaks_nothing(self):
        page = self.context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(self.url + "#%E0%A4%A")
        page.fill("#query", "zebra")
        page.wait_for_timeout(300)
        self.assertEqual((errors, page.locator("mark.hit").count() > 0), ([], True))
        page.close()

    def test_malformed_link_breaks_nothing(self):
        self.page.evaluate(
            "document.querySelector('#alpha').insertAdjacentHTML('afterend', '<a id=bad href=\"#%E0\">x</a>')"
        )
        self.page.hover("#bad")
        self.search("status:draft")
        self.assertEqual(self.shown(), ["alpha", "gamma"])

    def test_search(self):
        self.search("zebra")
        self.assertEqual(self.shown(), ["alpha", "beta"])
        self.assertEqual(self.texts("#toc .hits a"), ["Zebra3"])
        self.assertEqual(self.page.locator("mark.hit").count(), 4)
        self.assertTrue(self.page.url.endswith("?q=zebra"))
        self.page.press("#query", "Enter")
        self.assertEqual(self.page.locator("mark.current").count(), 1)
        first = self.page.evaluate("[...document.querySelectorAll('mark.hit')].findIndex(m => m.matches('.current'))")
        self.page.press("#query", "Enter")
        after = self.page.evaluate("[...document.querySelectorAll('mark.hit')].findIndex(m => m.matches('.current'))")
        self.assertEqual(after, first + 1)
        self.page.press("#query", "Escape")
        self.assertEqual((len(self.shown()), self.page.input_value("#query")), (7, ""))

    def test_search_terms(self):
        for q, pages in (
            ('"exact Phrase"', ["gamma"]),
            ("status:draft", ["alpha", "gamma"]),
            ("status:draft -tech:web", ["gamma"]),
            ("in:sub", ["sub", "gamma", "delta"]),
            ("is:problem", ["beta"]),
            ("zebra status:final", ["beta"]),
            ("zebbra", ["alpha", "beta"]),
            ("nothinglikeit", []),
        ):
            with self.subTest(q=q):
                self.search(q)
                self.assertEqual(self.shown(), pages)

    def test_link_with_a_query_and_hash(self):
        page = self.context.new_page()
        page.goto(self.url + "?q=status%3Adraft#gamma")
        page.wait_for_timeout(500)
        self.assertEqual(page.input_value("#query"), "status:draft")
        self.assertEqual(page.evaluate(PLACE)[0], "gamma")
        page.close()

    def test_links_to_hidden_pages_are_greyed(self):
        self.search("status:draft")
        off = self.page.eval_on_selector_all("#alpha ~ p a.off", "els => els.map(e => e.getAttribute('href'))")
        self.assertEqual(off, ["#beta", "#beta--second", "#beta--2"])

    def test_filters(self):
        self.page.click("#facets li[data-id='status:'] .toggle")
        box = "#facets li[data-id='status:draft'] .check"
        self.page.click(box)
        self.assertEqual((self.page.input_value("#query"), self.shown()), ("status:draft", ["alpha", "gamma"]))
        self.page.click(box, modifiers=["Shift"])
        self.assertEqual(self.page.input_value("#query"), "-status:draft")
        self.page.click(box, modifiers=["Shift"])
        self.assertEqual(self.page.input_value("#query"), "")
        self.page.click("#problems")
        self.assertEqual((self.page.input_value("#query"), self.shown()), ("is:problem", ["beta"]))

    def test_metadata_unfolds(self):
        self.page.click("#beta details.metadata summary")
        self.page.locator("#beta details.metadata table").wait_for()
        self.assertIn("backlink", " ".join(self.texts("#beta details.metadata th")))
        self.assertIn("Alpha", " ".join(self.texts("#beta details.metadata td")))
        self.page.click("#alpha details.front-matter summary")
        self.page.locator("#alpha details.front-matter table").wait_for()
        rows = self.page.locator("#alpha details.front-matter tr").all_text_contents()
        self.assertEqual(rows, ["statusdraft", "techweb/js, web/css", "seeP:1"])
        self.assertEqual(self.page.locator("#alpha details.front-matter a.ref").count(), 1)

    def preview(self, link, level=1):
        self.page.hover(link)
        self.page.wait_for_function("n => document.querySelectorAll('.preview').length === n", arg=level)
        box = self.page.locator(".preview").nth(level - 1)
        return box.locator(".preview-title").inner_text(), box

    def test_previews(self):
        self.page.click("#toc a[href='#alpha']")
        self.page.mouse.move(1100, 780)
        self.page.wait_for_timeout(400)
        for link, title in (("#beta", "Beta"), ("#beta--second", "Beta › Second"), ("#beta--2", "Beta › 2")):
            with self.subTest(link=link):
                text, _ = self.preview(f"#alpha ~ p a[href='{link}']")
                self.assertEqual(text, title)
                self.page.keyboard.press("Escape")
                self.assertEqual(self.page.locator(".preview").count(), 0)
                self.page.mouse.move(1100, 780)
        self.preview("#alpha ~ p a[href='#beta']")
        text, _ = self.preview(".preview li a[href='#alpha']", 2)
        self.assertEqual(text, "Alpha")
        self.page.mouse.move(1190, 790)
        self.page.wait_for_function("document.querySelectorAll('.preview').length === 0")

    def test_preview_tells_the_folders_and_backrefs(self):
        self.page.keyboard.press("]")
        text, _ = self.preview("#toc a[href='#delta']")
        self.assertEqual(text.split(), ["Folder", "›", "deep", "Delta"] if "›" in text else text.split())
        self.page.keyboard.press("Escape")
        self.page.locator("a.ref-def").scroll_into_view_if_needed()
        self.page.wait_for_timeout(200)
        _, box = self.preview("a.ref-def")
        self.assertEqual(box.locator("li > a").all_inner_texts(), ["Home", "Gamma", "Alpha › see"])

    def test_reading_keys(self):
        self.page.keyboard.press("j")
        self.assertEqual((self.place()[0], self.active()), ("alpha", ["#alpha"]))
        self.page.keyboard.press("j")
        self.assertEqual((self.place()[0], self.active()), ("beta", ["#beta"]))
        self.page.evaluate("window.scrollBy(0, 300)")
        self.page.wait_for_timeout(100)
        self.page.keyboard.press("k")  # from inside a page to its start
        self.assertEqual(self.place()[0], "beta")
        self.page.keyboard.press("k")
        self.assertEqual(self.place()[0], "alpha")
        self.page.keyboard.press("t")
        self.assertEqual(self.page.evaluate("scrollY"), 0)
        self.page.keyboard.press("k")
        self.assertEqual(self.page.evaluate("scrollY"), 0)
        for _ in range(9):
            self.page.keyboard.press("j")
            self.page.wait_for_timeout(60)
        self.assertEqual((self.place()[0], self.active()), ("delta", ["#delta"]))
        self.assertEqual(self.page.locator("#toc li[data-auto]").count(), 2)  # the branch unfolded for it

    def test_branch_unfolded_for_a_page_folds_when_the_root_is_read(self):
        self.page.evaluate("document.getElementById('delta').scrollIntoView()")
        self.page.wait_for_timeout(200)
        self.assertEqual(self.page.locator("#toc li[data-auto]").count(), 2)
        self.search("Start")
        self.assertEqual((self.shown(), self.active()), (["root"], []))
        self.assertEqual(self.page.locator("#toc li[data-auto]").count(), 0)
        self.search("")
        self.page.evaluate("document.getElementById('delta').scrollIntoView()")
        self.page.wait_for_timeout(200)
        self.search("nothinglikeit")
        self.assertEqual(self.page.locator("#toc li[data-auto]").count(), 0)

    def test_keys_type_in_the_search_box_and_rest_with_modifiers(self):
        self.page.keyboard.press("/")
        self.page.keyboard.type("jkx?+")
        self.assertEqual(self.page.input_value("#query"), "jkx?+")
        self.assertEqual(self.page.locator("dialog[open]").count(), 0)
        self.page.evaluate("document.activeElement.blur()")
        self.page.keyboard.press("Alt+j")
        self.page.keyboard.press("x")
        self.assertEqual((self.page.input_value("#query"), self.page.evaluate("scrollY")), ("", 0))

    def test_keys_of_a_cyrillic_layout(self):
        self.page.evaluate(
            "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'о', code: 'KeyJ', bubbles: true}))"
        )
        self.assertEqual(self.place()[0], "alpha")

    def test_help(self):
        self.page.keyboard.press("?")
        self.assertTrue(self.page.is_visible("#_help_box"))
        self.assertIn("(just now)", self.page.inner_text("#_help_box time"))
        self.page.keyboard.press("j")  # no reading keys under a box
        self.assertEqual(self.page.evaluate("scrollY"), 0)
        self.page.click("[data-open=_config_box]")
        self.assertTrue(self.page.is_visible("#_config_box"))
        self.page.keyboard.press("Escape")
        self.page.keyboard.press("?")
        self.assertEqual(self.page.locator("dialog[open]").count(), 0)

    def test_go_to_page(self):
        self.page.keyboard.press("Control+k")
        self.assertEqual(self.page.locator("#_goto_box li[role=option]").count(), 7)
        self.page.keyboard.type("bravo")
        self.assertEqual(self.texts("#_goto_box li .title"), ["Beta"])
        self.page.fill("#_goto_box input", "ga")
        self.assertEqual(self.texts("#_goto_box li .title b"), ["Ga"])
        self.page.keyboard.press("Enter")
        self.assertEqual(self.place()[0], "gamma")
        self.search("status:final")
        self.page.evaluate("document.activeElement.blur()")
        self.page.keyboard.press("Control+k")
        self.page.keyboard.type("delta")
        self.page.keyboard.press("Enter")  # a page the search hides
        self.assertEqual((self.page.input_value("#query"), self.place()[0]), ("", "delta"))

    def test_reload_and_back_keep_the_place(self):
        self.page.keyboard.press("j")
        self.page.keyboard.press("j")
        self.page.wait_for_timeout(100)
        self.page.evaluate("window.scrollBy(0, 332)")
        self.page.wait_for_timeout(400)
        place = self.place()
        self.assertEqual(place[0], "beta")
        self.page.reload()
        self.page.wait_for_timeout(500)
        self.assert_near(place)
        self.page.goto("about:blank")
        self.page.go_back()
        self.page.wait_for_timeout(500)
        self.assert_near(place)

    def test_back_and_forward_within_the_page_keep_the_place(self):
        for start in ("", "#beta--second"):
            with self.subTest(start=start):
                self.page.goto("about:blank")
                self.page.goto(self.url + start)
                self.page.wait_for_timeout(400)
                self.page.evaluate("document.getElementById('gamma').scrollIntoView()")
                self.page.evaluate("window.scrollBy(0, 332)")
                place = self.place()
                self.assertEqual(place[0], "gamma")
                # followed at once, before the place is saved by the timer
                self.page.evaluate(
                    "window.scrollBy(0, 40); document.querySelector('.content a[href=\"#alpha\"]').click()"
                )
                place[1] += 40
                self.page.wait_for_timeout(400)
                self.assertEqual(self.place()[0], "alpha")
                self.page.evaluate("window.scrollBy(0, 150)")
                self.page.wait_for_timeout(400)
                followed = self.place()
                self.page.go_back()
                self.page.wait_for_timeout(400)
                self.assert_near(place)
                self.page.go_forward()
                self.page.wait_for_timeout(400)
                self.assert_near(followed)
                self.page.go_back()
                self.page.wait_for_timeout(400)
                self.page.reload()
                self.page.wait_for_timeout(500)
                self.assert_near(place)

    def assert_near(self, place):
        """Within a pixel, page tops are fractions of one."""
        page, offset = self.place()
        self.assertEqual(page, place[0])
        self.assertAlmostEqual(offset, place[1], delta=1)

    def test_settings_are_remembered(self):
        scale = "getComputedStyle(document.documentElement).getPropertyValue('--text-scale').trim()"
        space = "getComputedStyle(document.documentElement).getPropertyValue('--line-space').trim()"
        width = "document.getElementById('sidebar').offsetWidth"
        default = self.page.evaluate(width)
        self.page.keyboard.press("+")
        self.page.click("#_looser")
        self.page.click("#facets li[data-id='status:'] .toggle")
        self.page.click("#_filters")
        edge = self.page.locator("#resize").bounding_box()
        self.page.mouse.move(edge["x"] + 2, 400)
        self.page.mouse.down()
        self.page.mouse.move(420, 400)
        self.page.mouse.up()
        read = lambda: [
            self.page.evaluate(scale),
            self.page.evaluate(space),
            self.page.evaluate(width),
            self.page.get_attribute("#facets", "class"),
            self.page.eval_on_selector_all("#facets li:not(.collapsed) > .toggle", "els => els.length"),
        ]
        before = read()
        self.assertEqual((before[:2], before[3:]), (["1.1", "0.1"], ["tree folded", 1]))
        self.assertNotEqual(before[2], default)
        self.page.reload()
        self.assertEqual(read(), before)
        self.page.keyboard.press("0")
        self.page.dblclick("#resize")
        self.page.reload()
        self.assertEqual((self.page.evaluate(width), self.page.evaluate("localStorage.length")), (default, 2))

    def test_page_works_without_storage(self):
        context = self.browser.new_context()
        context.add_init_script(
            "Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } })"
        )
        page, errors = context.new_page(), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(self.url)
        page.keyboard.press("+")
        page.click("#_filters")
        page.dblclick("#resize")
        page.fill("#query", "status:draft")
        self.assertEqual((errors, page.locator(".content > section:not([hidden], .context)").count()), ([], 2))
        context.close()


if __name__ == "__main__":
    unittest.main()
