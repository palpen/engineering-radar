# Engineering Radar

A small, local tool for finding worthwhile posts from public engineering blogs. It ranks recent links for marketplace engineering, search and ranking, ads, experiments, applied AI, and production tradeoffs. It produces a shortlist for editorial review, not generated summaries.

## Run it

Requires Python 3.9+ and no third-party packages.

```sh
python3 radar.py --list-sources
python3 radar.py --days 14 --limit 5
python3 radar.py --source yelp --source meta --output output/candidates.md
python3 -m unittest discover -v
```

The publisher list is in [sources.json](sources.json). Entries with a `feed` are polled over HTTPS, at most once per source during a scan, excluding normal redirects. Other entries, including the [Netflix TechBlog archive](https://netflixtechblog.com/all), are listed for manual review. A blocked or broken feed is reported, not retried or treated as empty. Exit status 1 means no selected feed could be read; 2 means invalid input or a local error.

## Selection and history

Matches in titles count more than matches in feed descriptions. Candidates are ranked by topic score, then date, and deduplicated by URL after removing common tracking parameters. Undated and out-of-window entries are skipped. Prefer posts that explain a real engineering decision, tradeoff, or result. Read the original and verify dates and claims before adding a summary.

To exclude previously shortlisted links on later runs, opt in to local history:

```sh
python3 radar.py --output output/candidates.md --seen .radar-state/seen.json --remember
```

Omit `--remember` when previewing; with it, shortlisted URLs are recorded only after the report is written. Keep the source registry trusted. Runtime output and local history are ignored by Git. No logins, private bookmarks, API keys, browser automation, or delivery scheduler are required or included.
