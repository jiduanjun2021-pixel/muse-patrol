#!/usr/bin/env python3
"""Muse 窝点巡逻抓取脚本（拉取版）。

每 3 天由 GitHub Actions 运行一次，抓取 Muse 相关站点的新帖，
输出 items.json 到仓库根目录，供空间侧拉取入库。
纯标准库，零依赖。单站失败隔离跳过，不拖垮整轮。

items 每条字段：source/title/url 必填，
dateText(YYYY-MM-DD)/dateKind/rawText(<=4000)/summaryZh/tags(<=6) 可选。
只包含公开帖子数据，不含任何隐私或密钥。
"""
import html
import json
import os
import re
import sys
import urllib.request
import urllib.error
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

UA = "muse-patrol/1.0 (+https://github.com/jiduanjun/muse-patrol; personal feed reader, runs every 3 days)"
TIMEOUT = 25
ROOT = os.path.dirname(os.path.abspath(__file__))


def fetch(url, accept="*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", "replace")


def clean(text, limit=4000):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def rss_date(s):
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except Exception:
        return ""


def parse_rss(xml_text):
    root = ElementTree.fromstring(xml_text)
    out = []
    for it in root.iter("item"):
        def g(tag):
            el = it.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        cats = [ (c.text or "").strip() for c in it.findall("category") if c.text ]
        out.append({
            "title": clean(g("title"), 300),
            "url": g("link"),
            "dateText": rss_date(g("pubDate")),
            "rawText": clean(g("description")),
            "tags": cats[:6],
        })
    return out


def fetch_muse_bot_hub():
    """中文目录：Astro 静态页 a.card，自带中文摘要 -> summaryZh。"""
    page = fetch("https://ddhjy.github.io/muse-bot-hub/")
    cutoff = (date.today() - timedelta(days=4)).isoformat()
    items = []
    # 卡片：<a class="card" href=... data-added=... data-tags=...> <h2>标题</h2> <p>摘要</p>
    card_re = re.compile(
        r'<a[^>]*class="card"[^>]*href="(?P<url>[^"]+)"[^>]*data-added="(?P<added>[^"]*)"'
        r'(?:[^>]*data-tags="(?P<tags>[^"]*)")?[^>]*>(?P<body>.*?)</a>',
        re.S,
    )
    for m in card_re.finditer(page):
        added = m.group("added")[:10]
        if added and added < cutoff:
            continue
        body = m.group("body")
        h2 = re.search(r"<h2[^>]*>(.*?)</h2>", body, re.S)
        p = re.search(r"<p[^>]*>(.*?)</p>", body, re.S)
        title = clean(h2.group(1), 300) if h2 else ""
        summary = clean(p.group(1)) if p else ""
        if not title or not m.group("url"):
            continue
        tags = [t.strip() for t in (m.group("tags") or "").split(",") if t.strip()][:6]
        items.append({
            "source": "muse-bot-hub",
            "title": title,
            "url": html.unescape(m.group("url")),
            "dateText": added,
            "dateKind": "added",
            "rawText": summary,
            "summaryZh": summary,
            "tags": tags,
        })
    return items


def fetch_ship():
    items = []
    for it in parse_rss(fetch("https://shipwithmuse.live/rss.xml")):
        if not it["title"] or not it["url"]:
            continue
        items.append({
            "source": "shipwithmuse",
            "title": it["title"],
            "url": it["url"],
            "dateText": it["dateText"],
            "dateKind": "published",
            "rawText": it["rawText"],
            "tags": it["tags"],
        })
    return items


def fetch_awesome():
    """awesome-muse README 增量：与 state/awesome-urls.json 快照 diff。"""
    md = fetch("https://raw.githubusercontent.com/cszach/awesome-muse/main/README.md")
    state_path = os.path.join(ROOT, "state", "awesome-urls.json")
    known = set()
    if os.path.exists(state_path):
        try:
            known = set(json.load(open(state_path, encoding="utf-8")))
        except Exception:
            known = set()
    items, seen, section = [], set(), ""
    for line in md.splitlines():
        h = re.match(r"^#{2,3}\s+(.*)", line)
        if h:
            section = clean(h.group(1), 80)
            continue
        m = re.match(r"^\s*[-*]\s+\[([^\]]+)\]\((https?://[^)\s]+)\)\s*[-–—:]?\s*(.*)", line)
        if not m:
            continue
        title, url, desc = clean(m.group(1), 300), m.group(2), clean(m.group(3), 1000)
        seen.add(url)
        if url in known:
            continue
        items.append({
            "source": "awesome-muse",
            "title": title,
            "url": url,
            "dateText": date.today().isoformat(),
            "dateKind": "seen",
            "rawText": (desc + ("（分类：" + section + "）" if section else ""))[:4000],
            "tags": [section] if section else [],
        })
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False, indent=0)
    return items


def fetch_25ch():
    items = []
    for it in parse_rss(fetch("https://25ch.jp/rss.xml")):
        if not it["title"] or not it["url"]:
            continue
        board = it["tags"][0] if it["tags"] else ""
        items.append({
            "source": "25ch",
            "title": it["title"],
            "url": it["url"],
            "dateText": it["dateText"],
            "dateKind": "published",
            "rawText": (it["title"] + ("（板：" + board + "）" if board else ""))[:4000],
            "tags": it["tags"],
        })
    return items


def fetch_reddit():
    data = json.loads(fetch(
        "https://www.reddit.com/r/MuseAgent/new.json?limit=30",
        accept="application/json",
    ))
    items = []
    for child in data.get("data", {}).get("children", []):
        d = child.get("data", {})
        if not d.get("title") or not d.get("permalink"):
            continue
        items.append({
            "source": "reddit",
            "title": clean(d["title"], 300),
            "url": "https://www.reddit.com" + d["permalink"],
            "dateText": date.fromtimestamp(d.get("created_utc", 0)).isoformat() if d.get("created_utc") else "",
            "dateKind": "published",
            "rawText": clean(d.get("selftext", "")),
            "tags": [],
        })
    return items


def fetch_linuxdo():
    data = json.loads(fetch(
        "https://linux.do/tag/muse.json",
        accept="application/json",
    ))
    items = []
    for t in data.get("topic_list", {}).get("topics", [])[:30]:
        if not t.get("title") or not t.get("id"):
            continue
        items.append({
            "source": "linuxdo",
            "title": clean(t["title"], 300),
            "url": "https://linux.do/t/topic/%s" % t["id"],
            "dateText": (t.get("created_at") or "")[:10],
            "dateKind": "published",
            "rawText": clean(t.get("excerpt", "")),
            "tags": [],
        })
    return items


def fetch_musebook():
    # SPA 站点，公开接口未验证；只探活首页，拿不到结构化数据就如实跳过。
    page = fetch("https://musebook.lol/")
    if "<div id=\"root\"" in page or "id=\"app\"" in page:
        raise RuntimeError("SPA shell, no structured data via plain fetch")
    return []


FETCHERS = [
    ("muse-bot-hub", fetch_muse_bot_hub),
    ("shipwithmuse", fetch_ship),
    ("awesome-muse", fetch_awesome),
    ("25ch", fetch_25ch),
    ("reddit", fetch_reddit),
    ("linuxdo", fetch_linuxdo),
    ("musebook", fetch_musebook),
]


def main():
    all_items, report = [], []
    for name, fn in FETCHERS:
        try:
            items = fn()
            all_items.extend(items)
            report.append((name, len(items), "ok"))
        except Exception as e:
            report.append((name, 0, "skipped: %s" % str(e)[:160]))
    # 按 (source,url) 去重，保留先出现的
    seen, deduped = set(), []
    for it in all_items:
        key = (it["source"], it["url"])
        if key in seen or not it["title"] or not it["url"]:
            continue
        seen.add(key)
        deduped.append(it)
    out = {
        "generatedAt": date.today().isoformat(),
        "items": deduped,
    }
    with open(os.path.join(ROOT, "items.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    lines = ["## Muse 窝点巡逻抓取结果", ""]
    for name, n, status in report:
        lines.append("- %s: %d 条（%s）" % (name, n, status))
    lines.append("- 合计去重后: %d 条" % len(deduped))
    summary = "\n".join(lines)
    print(summary)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(summary + "\n")
    # 四站直抓全挂才算整轮失败
    core_ok = any(n > 0 for name, n, _ in report if name in
                  ("muse-bot-hub", "shipwithmuse", "awesome-muse", "25ch"))
    return 0 if core_ok else 1


if __name__ == "__main__":
    sys.exit(main())
