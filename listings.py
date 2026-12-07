"""Read dated article cards from public engineering indexes."""

import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit


class ListingParser(HTMLParser):
    def __init__(self, layout, site):
        super().__init__()
        self.layout = layout
        self.site = site
        self.card_tag = None
        self.depth = 0
        self.anchor = None
        self.posts = {}

    def is_card(self, tag, attrs):
        classes = attrs.get("class", "").split()
        if self.layout == "uber":
            return attrs.get("data-testid") == "newsroom-article-feed-card"
        if self.layout == "linkedin":
            return tag == "li" and "grid-post" in classes
        if self.layout == "anthropic":
            return tag == "article" and "data-listing-row" in attrs
        if self.layout == "feeder":
            return tag == "li" and "dfp-post" in classes
        raise ValueError("unknown listing layout")

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if not self.depth:
            if not self.is_card(tag, attrs):
                return
            self.card_tag = tag
            self.title = self.url = ""
            self.date = None
        if tag == self.card_tag:
            self.depth += 1
        if tag == "time" and attrs.get("datetime"):
            self.date = datetime.fromisoformat(attrs["datetime"].replace("Z", "+00:00"))
        if tag == "a" and attrs.get("href"):
            classes = attrs.get("class", "")
            if self.layout == "linkedin" and "grid-post__link" not in classes:
                return
            self.anchor = urljoin(self.site, attrs["href"])
            self.parts = []

    def handle_data(self, data):
        if not self.depth:
            return
        if self.anchor:
            self.parts.append(data)
        value = data.strip()
        if not self.date and re.fullmatch(r"[A-Za-z]{3,9} \d{1,2}, \d{4}", value):
            for fmt in ("%B %d, %Y", "%b %d, %Y"):
                try:
                    self.date = datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            title = "".join(self.parts).strip()
            if self.layout == "feeder" and title:
                title = title.splitlines()[0]
            if title and urlsplit(self.anchor).hostname == urlsplit(self.site).hostname:
                self.title, self.url = " ".join(title.split()), self.anchor
            self.anchor = None
        if self.depth and tag == self.card_tag:
            self.depth -= 1
            if not self.depth and self.title and self.date:
                self.posts[self.url] = self.title, self.date
                self.anchor = None
