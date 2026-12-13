"""종목 뉴스 제목 수집 (구글 뉴스 RSS, 별도 키 불필요). 기사 본문은 저장하지 않는다."""
import re
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests

UA = {"User-Agent": "Mozilla/5.0 (stock-filter bot)"}


def fetch(name, limit=5):
    q = urllib.parse.quote(f'"{name}" when:3d')
    url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    try:
        r = requests.get(url, headers=UA, timeout=10)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception:
        return []
    items, seen = [], set()
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        if name not in title or title in seen:
            continue
        seen.add(title)
        try:
            date = parsedate_to_datetime(it.findtext("pubDate")).astimezone().strftime("%m-%d")
        except Exception:
            date = ""
        items.append({
            "date": date,
            "title": re.sub(r"\s+", " ", title),
            "source": src,
            "link": it.findtext("link") or "",
        })
        if len(items) >= limit:
            break
    return items
