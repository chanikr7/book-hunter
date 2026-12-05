"""מתאם ל-obook / קפה ספר (obook.co.il), מחסן וחנות בכרמיאל.

כמו בסיפור חוזר, אין קובץ קטלוג, אז מחפשים כל שורה ברשימה בנפרד
דרך דף החיפוש (/חיפוש?q=...). החיפוש באתר מחפש גם בשם הספר וגם במחבר.
- שורה עם שם ספר: חיפוש לפי השם. רק אם בתוצאות אין אף עותק של הספר
  (גם לא כזה שאזל), מחפשים גם לפי המחבר.
- שורה עם מחבר בלבד: חיפוש לפי המחבר.
ההתאמה הסופית נעשית ב-hunter, כמו בכל מקור.

מדווחים רק על עותקים שבמלאי, וכברירת מחדל רק על משומשים (INCLUDE_NEW).
נבדק פעמיים ביום, כמו סיפור חוזר. בהרצה ידנית (Run workflow) נבדק תמיד.
"""

import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from matcher import match
from . import SkipRun

NAME = "obook"
DISPLAY_NAME = "obook / קפה ספר"
NEEDS_WISHLIST = True
LOCATION = "כרמיאל (משלוח, או איסוף מכרמיאל או מת\"א)"
SEARCH_URL = "https://www.obook.co.il/%D7%97%D7%99%D7%A4%D7%95%D7%A9"

INCLUDE_NEW = True           # True = לדווח גם על ספרים חדשים
RUN_HOURS_UTC = {6, 7, 8, 15, 16, 17}   # כ-08:00-11:00 ו-17:00-20:00 שעון ישראל
DELAY_SECONDS = 2
REQUEST_TIMEOUT = 20
TIME_BUDGET_SECONDS = 15 * 60

HEADERS = {
    "User-Agent": "book-hunter/1.0 (personal wishlist checker, twice a day)",
    "Accept": "text/html",
    "Accept-Language": "he,en;q=0.8",
}


def _should_run():
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        return True
    if os.environ.get("OBOOK_ALWAYS") == "1":
        return True
    return datetime.now(timezone.utc).hour in RUN_HOURS_UTC


def _log(msg):
    print(f"[{NAME}] {msg}", flush=True)


def _text(el):
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html):
    """כל העותקים בדף התוצאות, זמינים ושאזלו."""
    soup = BeautifulSoup(html, "html.parser")
    cards = []
    for card in soup.select("div.product-cube[data-prodid]"):
        link = card.select_one(".product-title a")
        if not link:
            continue
        badge = card.select_one("img.condition-badge")
        condition = (badge.get("alt") or "").strip() if badge else ""
        price_el = card.select_one(".product-price span")
        price = _text(price_el).replace("₪", "").strip()
        cards.append({
            "source": NAME,
            "source_name": DISPLAY_NAME,
            "id": card.get("data-prodid"),
            "title": _text(link),
            "author": ", ".join(_text(a) for a in card.select(".product-authors a")),
            "price": price,
            "condition": condition,          # "משומש" או "חדש"
            "location": LOCATION,
            "url": link.get("href", ""),
            "in_stock": card.select_one(".out-of-stock-circle-overlay") is None and bool(price),
        })
    return cards


def _get(query):
    url = SEARCH_URL + "?" + urllib.parse.urlencode({"q": query})
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _author_query(author):
    if "," in author:  # "Pratchett, Terry" -> "Terry Pratchett"
        last, _, first = author.partition(",")
        author = f"{first.strip()} {last.strip()}"
    return author.strip()


def fetch(wishlist):
    if not _should_run():
        raise SkipRun("checked only twice a day")

    started = time.monotonic()
    cache = {}
    requests = 0

    def search(query):
        nonlocal requests
        if query in cache:
            return cache[query]
        if time.monotonic() - started > TIME_BUDGET_SECONDS:
            raise TimeoutError(f"stopped after {requests} requests - site too slow")
        if requests:
            time.sleep(DELAY_SECONDS)
        requests += 1
        t0 = time.monotonic()
        cards = parse(_get(query))
        _log(f"'{query}': {len(cards)} results, {sum(c['in_stock'] for c in cards)} in stock, "
             f"{time.monotonic() - t0:.1f}s")
        cache[query] = cards
        return cards

    found = {}
    for wanted in wishlist:
        title = (wanted.get("title") or "").strip()
        author = _author_query(wanted.get("author") or "")
        if title:
            cards = search(title)
            loose = dict(wanted, max_price="")
            if author and not any(match(loose, c) for c in cards):
                cards = cards + search(author)
        else:
            cards = search(author)
        for c in cards:
            if c["in_stock"] and (INCLUDE_NEW or c["condition"] != "חדש"):
                found[c["id"]] = c

    _log(f"done: {requests} requests in {time.monotonic() - started:.0f}s")
    return list(found.values())
