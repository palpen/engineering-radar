"""Collect and rank public engineering-blog links without accounts or APIs."""

import argparse
import json
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import preferences
from listings import ListingParser

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 2 * 1024 * 1024
STOP_TRACKING = {"fbclid", "gclid", "mc_cid", "mc_eid"}
TOPICS = {
    "matching and discovery": (4, r"\b(match(?:ing|maker)|marketplaces?|retrieval|rank(?:ing|er|ers)|recommender|recommendation[s]?|search relevance|semantic ids?)\b"),
    "ads": (3, r"\b(ads|advertising|auction|bidding)\b"),
    "experiments and evaluation": (3, r"\b(evaluation|evaluators?|a/b tests?|experimentation|relevance|judges?|calibration|factuality)\b"),
    "applied AI": (2, r"\b(llms?|agentic|machine learning|generative ai|inference|language models?)\b"),
    "production tradeoffs": (1, r"\b(latency|reliability|observability|serving|throughput|incident|tradeoffs?)\b"),
}


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value):
    parser = TextOnly()
    parser.feed(value[:30000])
    return " ".join(" ".join(parser.parts).split())


def clean_url(url):
    if any(c.isspace() or c in "<>\\\"'" or ord(c) < 32 for c in url):
        return None
    try:
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.username or p.password:
            return None
        _ = p.port
        args = parse_qsl(p.query, keep_blank_values=True, max_num_fields=100)
    except ValueError:
        return None
    query = urlencode([(k, v) for k, v in args if not k.lower().startswith("utm_") and k.lower() not in STOP_TRACKING])
    return urlunsplit((p.scheme, p.netloc.lower(), p.path or "/", query, ""))


def when(raw):
    if not raw:
        return None
    try:
        date = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            date = parsedate_to_datetime(raw)
        except (ValueError, TypeError, OverflowError):
            return None
    return date.replace(tzinfo=date.tzinfo or timezone.utc).astimezone(timezone.utc)


def tag(element):
    return element.tag.rsplit("}", 1)[-1]


def field(node, *names):
    for name in names:
        for el in node:
            if tag(el) == name:
                return "".join(el.itertext()).strip()
    return ""


@dataclass(frozen=True)
class Entry:
    title: str
    url: str
    source: str
    date: datetime
    topics: tuple
    score: int


def classify(title, description):
    matches = []
    score = 0
    for label, (weight, pattern) in TOPICS.items():
        title_hit = re.search(pattern, title, re.I)
        if title_hit or re.search(pattern, description, re.I):
            matches.append(label)
            score += weight * (2 if title_hit else 1)
    return tuple(matches), score


def parse_feed(data, source, match=classify):
    if len(data) > MAX_BYTES:
        raise ValueError("feed exceeds size limit")
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", data, re.I) or b"\0" in data:
        raise ValueError("unsupported XML declaration or encoding")
    root = ET.fromstring(data)
    if tag(root) not in ("rss", "feed", "RDF"):
        raise ValueError("expected RSS or Atom")
    nodes = (el for el in root.iter() if tag(el) in ("item", "entry"))
    if source.get("category"):
        nodes = (node for node in nodes if any(
            tag(el) == "category" and (el.get("term") or el.text) == source["category"] for el in node
        ))
    for node in list(nodes)[:200]:
        title = plain(field(node, "title"))
        raw_link = next(
            ((el.attrib.get("href") or el.text or "").strip() for el in node
             if tag(el) == "link" and el.attrib.get("rel", "alternate") == "alternate"), ""
        )
        link = clean_url(urljoin(source["feed"], raw_link)) if raw_link else None
        date = when(field(node, "published", "pubDate", "date", "updated"))
        desc = " ".join(plain(field(node, name)) for name in ("summary", "description", "content", "encoded")).strip()
        if title and link and date:
            topics, score = match(title, desc)
            yield Entry(title, link, source["name"], date, topics, score)


class HTTPSOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if clean_url(newurl) is None:
            raise ValueError("refused a non-HTTPS redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(source):
    feed = source.get("feed") or source["site"]
    if clean_url(feed) is None:
        raise ValueError("expected an HTTPS feed URL")
    req = Request(feed, headers={
        "User-Agent": "EngineeringRadar/0.1",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/html",
    })
    with build_opener(HTTPSOnly()).open(req, timeout=8) as res:
        data = res.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("source exceeds size limit")
        return data


def listing_entries(data, source, layout, match=classify):
    parser = ListingParser(layout, source["site"])
    parser.feed(data.decode("utf-8"))
    parser.close()
    entries = []
    for link, (title, date) in parser.posts.items():
        url = clean_url(link)
        if url:
            topics, score = match(title, "")
            entries.append(Entry(title, url, source["name"], date, topics, score))
    if not entries:
        raise ValueError("no dated article cards found")
    return entries


def scan(source, match=classify):
    if source.get("listing"):
        return listing_entries(fetch(source), source, source["listing"], match), ""
    try:
        return list(parse_feed(fetch(source), source, match)), ""
    except (OSError, ValueError, ET.ParseError):
        if not source.get("fallback"):
            raise
    entries = listing_entries(fetch({"site": source["fallback"]}), source, "feeder", match)
    return entries, " (via Feeder index)"


def select(entries, *, now, days, seen, limit):
    cutoff = now - timedelta(days=days)
    ranked = sorted(entries, key=lambda e: (e.score, e.date, e.url), reverse=True)
    found = set(seen)
    picks = []
    for entry in ranked:
        if entry.url not in found and entry.score > 0 and cutoff <= entry.date <= now:
            picks.append(entry)
            found.add(entry.url)
            if len(picks) == limit:
                break
    return picks


def esc(value):
    return re.sub(r"([\\`*_[\]<>])", r"\\\1", value)


def render(picks, checks, archive_count, today):
    lines = ["# Engineering Radar candidates", "", today.isoformat(), "",
             "Links ranked from feed and listing metadata. Review the original before publishing.", ""]
    for e in picks:
        lines.extend([f"- [{esc(e.title)}](<{e.url}>) · {esc(e.source)} · {e.date.date().isoformat()}",
                      f"  Topics: {', '.join(e.topics)}."])
    if not picks:
        lines.append("No unseen matching entries from the sources that could be read.")
    lines.extend(["", "## Coverage", "", *[f"- {esc(line)}" for line in checks],
                  f"- {archive_count} selected registry sources are manual only, not checked by this command."])
    return "\n".join(lines) + "\n"


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(value)
            f.flush()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sources", type=Path, default=ROOT / "sources.json")
    p.add_argument("--source", action="append", help="Select a source ID. Repeat to select multiple.")
    p.add_argument("--list-sources", action="store_true", help="List source IDs without fetching.")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--seen", type=Path, help="Read URL history from this local JSON file.")
    p.add_argument("--remember", action="store_true", help="Record shortlisted URLs after writing output.")
    p.add_argument("--output", type=Path)
    p.add_argument("--profile", help="Reader profile name (defaults to default if saved).")
    p.add_argument("--set-preferences", metavar="TEXT", help="Save preferences for this profile and exit.")
    p.add_argument("--rules", type=Path, help="Use local JSON rules when saving, without calling a model.")
    p.add_argument("--show-preferences", action="store_true", help="Show the selected profile and its rules.")
    a = p.parse_args(argv)
    if a.rules and a.set_preferences is None:
        p.error("--rules requires --set-preferences")
    if a.days < 1 or a.limit < 1:
        p.error("--days and --limit must be positive")
    if a.remember and not (a.output and a.seen):
        p.error("--remember requires both --output and --seen")
    if a.seen and a.output and a.seen.resolve() == a.output.resolve():
        p.error("--output and --seen must be different files")
    try:
        path = preferences.profile_path(a.profile or "default")
        if a.set_preferences is not None:
            description = a.set_preferences.strip()
            if not description:
                raise ValueError("describe your preferences before saving")
            rules = (preferences.validate(json.loads(a.rules.read_text())) if a.rules
                     else preferences.compile_description(description))
            rules["description"] = description
            atomic(path, json.dumps(rules, indent=2, ensure_ascii=False) + "\n")
            print(f"Saved preferences to {path}")
            return 0
        match = classify
        if not a.list_sources and (a.profile or a.show_preferences or path.exists()):
            if not path.exists():
                raise ValueError(f"no saved profile at {path}; use --set-preferences first")
            rules = json.loads(path.read_text())
            match = preferences.classifier(rules)
            if a.show_preferences:
                print(json.dumps(rules, indent=2, ensure_ascii=False))
                return 0
        sources = json.loads(a.sources.read_text(encoding="utf-8"))
        if a.source:
            ids = set(a.source)
            missing = ids - {s["id"] for s in sources}
            if missing:
                p.error(f"unknown sources: {', '.join(sorted(missing))}")
            sources = [s for s in sources if s["id"] in ids]
        if a.list_sources:
            for s in sources:
                print(f"{s['id']}\t{'RSS' if s.get('feed') else 'listing' if s.get('listing') else 'manual'}\t{s['site']}")
            return 0
        seen = json.loads(a.seen.read_text(encoding="utf-8")) if a.seen and a.seen.exists() else []
        if not isinstance(seen, list) or not all(isinstance(x, str) for x in seen):
            raise ValueError("seen history must be a JSON list of URL strings")
        now = datetime.now(timezone.utc)
        entries, checks = [], []
        manual = passed = 0
        for source in sources:
            if not (source.get("feed") or source.get("listing")):
                manual += 1
                continue
            try:
                parsed, note = scan(source, match)
                entries.extend(parsed)
                passed += 1
                checks.append(f"{source['name']}: {len(parsed)} dated entries{note}")
            except (OSError, ValueError, ET.ParseError) as exc:
                checks.append(f"{source['name']}: unavailable ({getattr(exc, 'code', type(exc).__name__)})")
        picks = select(entries, now=now, days=a.days, seen=seen, limit=a.limit)
        output = render(picks, checks, manual, now.date())
        if a.output:
            atomic(a.output, output)
        else:
            print(output, end="")
        if a.remember and picks:
            atomic(a.seen, json.dumps(sorted(set(seen) | {e.url for e in picks}), indent=2) + "\n")
        return 0 if passed else 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Engineering Radar: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
