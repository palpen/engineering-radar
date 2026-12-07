# Engineering Radar

A small, local tool for finding worthwhile posts from public engineering blogs. Each reader can personalize the shortlist. Without a profile, it ranks by the built-in engineering topics. It produces a shortlist for editorial review, not generated summaries.

## Run it

Requires Python 3.9+ and no third-party packages.

```sh
python3 radar.py --list-sources
python3 radar.py --days 14 --limit 5
python3 radar.py --source yelp --source meta --output output/candidates.md
python3 -m unittest discover -v
```

Each run checks all 19 publishers in the [source list](sources.json) unless you select individual sources. Sixteen have RSS or Atom feeds. Uber, LinkedIn, and Anthropic are scanned from dated article cards on their public engineering pages. OpenAI’s news feed is filtered to its Engineering category.

If DoorDash’s engineering feed fails, the scanner tries [Feeder’s public DoorDash index](https://feeder.co/discover/294025c9c8/careersatdoordash-com-engineering-blog). That index can lag the publisher. The coverage report identifies when Feeder supplied the links and shows how many dated entries each source returned before shortlist filtering. Exit status 1 means every selected source failed and 2 means invalid input or a local error.

## Personalize your shortlist

Save your interests in your own words. Free-form setup needs an `OPENAI_API_KEY` in your environment. This command sends the description to OpenAI once to turn it into editable phrase rules. Future scans match locally.

```sh
python3 radar.py --set-preferences "I follow database reliability. Show me incident reviews that explain recovery. Skip product launches."
python3 radar.py --show-preferences
python3 radar.py --days 14
```

Each operating-system user has a separate default profile. To keep multiple profiles under one account, add `--profile NAME` when saving, viewing, or scanning. Saving again replaces just that profile. The saved JSON lives under `~/.config/engineering-radar/profiles/` (or `$XDG_CONFIG_HOME/engineering-radar/profiles/`). If you use URL history, choose a separate `--seen` file for each profile.

For setup without an API key, copy [the marketplace example](marketplace.json), edit its phrase lists, and import it:

```sh
python3 radar.py --profile marketplace --set-preferences "Marketplace search, ads, ranking and applied AI case studies" --rules marketplace.json
python3 radar.py --profile marketplace
```

A candidate needs a phrase from `topics` and at least one phrase from each `required` group. Any `exclude_titles` match removes it. Matching uses whole words and phrases in the headline and available feed text. A listing with only a headline may lack enough evidence to qualify. An empty shortlist is valid.

## Selection and history

Matches in titles count more than matches in feed descriptions. Candidates are ranked by topic score, then date, and deduplicated by URL after removing common tracking parameters. Undated and out-of-window entries are skipped. Prefer posts that explain a real engineering decision, tradeoff, or result. Read the original and verify dates and claims before adding a summary.

To exclude previously shortlisted links on later runs, opt in to local history:

```sh
python3 radar.py --output output/candidates.md --seen .radar-state/seen.json --remember
```

Omit `--remember` when previewing; with it, shortlisted URLs are recorded only after the report is written. Keep the source registry trusted. Runtime output and local history are ignored by Git. Scanning public sources requires no login or API key.
