"""Save a reader's description alongside inspectable phrase-matching rules."""
import json
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen


def profile_path(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise ValueError("profile names use 1–64 letters, digits, underscores or hyphens")
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "engineering-radar" / "profiles" / f"{name}.json"


def validate(rules):
    if not isinstance(rules, dict):
        raise ValueError("profile must be a JSON object")
    for key in ("topics", "required", "exclude_titles"):
        if not isinstance(rules.get(key), list):
            raise ValueError(f"profile needs a list for {key}")
    if not rules["topics"]:
        raise ValueError("provide at least one topic")
    for group in [rules["topics"], *rules["required"], rules["exclude_titles"]]:
        if not isinstance(group, list) or any(not isinstance(x, str) or not x.strip() for x in group):
            raise ValueError("each profile rule must contain text phrases")
    if any(not group for group in rules["required"]):
        raise ValueError("required groups must contain at least one phrase")
    return rules


def compile_description(description):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ValueError("set OPENAI_API_KEY for free-form setup, or use --rules with a local JSON file")
    prompt = ("Translate the reader's preferences into a JSON object containing topics "
              "(alternative literal words or phrases), required (groups of alternative phrases, "
              "one group per mandatory condition), and exclude_titles (literal phrases indicating "
              "unwanted headlines). Include common synonyms and inflections. Choose specific terms "
              "likely to occur in engineering posts. Empty arrays are valid except for topics.")
    data = {"model": "gpt-4.1-mini", "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": description}]}
    req = Request("https://api.openai.com/v1/chat/completions", data=json.dumps(data).encode(),
                  headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urlopen(req, timeout=45) as response:
        answer = json.load(response)
    try:
        return validate(json.loads(answer["choices"][0]["message"]["content"]))
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as exc:
        raise ValueError("could not interpret the model's rules, existing profile preserved") from exc


def classifier(rules):
    validate(rules)

    def pattern(phrases):
        return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, phrases)) + r")(?!\w)", re.I)

    topics = [(term, pattern([term])) for term in rules["topics"]]
    required = [pattern(group) for group in rules["required"]]
    excluded = pattern(rules["exclude_titles"]) if rules["exclude_titles"] else None

    def match(title, description):
        text = f"{title} {description}"
        if (excluded and excluded.search(title)) or not all(p.search(text) for p in required):
            return (), 0
        hits = [(term, 2 if p.search(title) else 1) for term, p in topics if p.search(text)]
        return tuple(term for term, _ in hits), sum(weight for _, weight in hits)

    return match
