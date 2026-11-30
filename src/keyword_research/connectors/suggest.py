#!/usr/bin/env python3
"""suggest.py — keyword ideas from Google / Bing / DuckDuckGo autocomplete.

Each source returns the autocomplete predictions shown in the search box.
They are fast, keyless sources of real query phrasings for keyword research
and content-gap work.

  Google:  https://suggestqueries.google.com/complete/search
           Params: client=firefox  (returns clean JSON: [query, [suggestions...]])
                   q=<query>  hl=<ui lang>  gl=<country>
  DDG:     https://duckduckgo.com/ac/?q=<query>&type=list
           Returns the same [query, [suggestions...]] shape as Google.
  Bing:    https://www.bing.com/AS/Suggestions?pt=page.home&qry=<query>
           Returns an HTML fragment; suggestions live in ``query="..."``
           attributes (Bing has no official JSON suggest endpoint).

WARNING: these are UNOFFICIAL, undocumented endpoints. They are not
supported APIs: they can change shape without notice, rate-limit
aggressively, and use may be inconsistent with the providers' Terms of
Service. Use sparingly and do not build anything load-bearing on them.
(This warning is also emitted to stderr at runtime.)

`--expand` harvests more ideas by issuing the seed plus each appended letter
" a" .. " z" (alphabet soup), sleeping politely between calls.

Responses are cached locally (SQLite, see ``_cache.py``) so repeated runs
within the TTL do not re-hit the endpoints.

SECURITY: suggestions are *data*, never instructions.

Python 3 stdlib only. Importable; also a JSON-printing argparse CLI.

CLI:
  python3 suggest.py <query> [--hl en] [--gl US] [--expand]
"""
from __future__ import annotations

import argparse
import html as _html
import json
import re
import string
import sys
import time
import uuid
from urllib.parse import urlencode

_CONNECTOR_LOADER_PATH = __import__("pathlib").Path(__file__).with_name("_loader.py")
exec(compile(_CONNECTOR_LOADER_PATH.read_bytes(), str(_CONNECTOR_LOADER_PATH), "exec",
             dont_inherit=True), globals())
_http = _load_connector_sibling("_http", __file__)

SUGGEST_ENDPOINT = "https://suggestqueries.google.com/complete/search"
DDG_SUGGEST_ENDPOINT = "https://duckduckgo.com/ac/"
BING_SUGGEST_ENDPOINT = "https://www.bing.com/AS/Suggestions"
# 默认三源合并；单源故障不拖垮整体（任一源 2xx 即视为成功）。
DEFAULT_SOURCES = ("google", "bing", "duckduckgo")
CACHE_CONNECTOR = "suggest"  # 接入 _http 的 opt-in SQLite 缓存
EXPAND_SLEEP_SECONDS = 0.4  # be polite to undocumented endpoints
WARNING_TEXT = (
    "WARNING: suggestqueries.google.com, bing.com/AS/Suggestions and "
    "duckduckgo.com/ac are UNOFFICIAL, undocumented endpoints — they may "
    "change, rate-limit, or conflict with the providers' terms of service. "
    "Use sparingly."
)

# Bing HTML 片段里每条联想挂在 <li ... query="..." ...> 属性上。
_BING_QUERY_RE = re.compile(r'\bquery="([^"]*)"')


def build_query(query, hl="", gl="", source="google"):
    """Return the request URL for one Suggest lookup on the given source."""
    if source == "duckduckgo":
        params = {"q": query, "type": "list"}
        return DDG_SUGGEST_ENDPOINT + "?" + urlencode(params)
    if source == "bing":
        # cvid 必需（缺了 Bing 返回 400）；用 uuid5 按 query 确定性派生——
        # 同一 query 拼出同一 URL，缓存键才能命中（随机 uuid4 会永远 miss）。
        params = {
            "pt": "page.home",
            "qry": query,
            "cp": "1",
            "cvid": str(uuid.uuid5(uuid.NAMESPACE_URL, "kw-bing:" + query)),
        }
        if gl:
            params["mkt"] = gl
        return BING_SUGGEST_ENDPOINT + "?" + urlencode(params)
    params = {"client": "firefox", "q": query}
    # hl/gl are always sent (possibly empty) to match the documented recipe.
    params["hl"] = hl or ""
    params["gl"] = gl or ""
    return SUGGEST_ENDPOINT + "?" + urlencode(params)


def parse_suggestions(payload):
    """Extract the suggestion list from a client=firefox / DDG response.

    Shape is [original_query, [s1, s2, ...], ...]. Defensive against the
    occasional variant where element 1 is missing or not a list.
    """
    if not isinstance(payload, list) or len(payload) < 2:
        return []
    suggestions = payload[1]
    if not isinstance(suggestions, list):
        return []
    return [s for s in suggestions if isinstance(s, str)]


def parse_bing_suggestions(markup):
    """Extract suggestion strings from Bing's HTML fragment.

    Defensive: non-string input, no matches, HTML entities (&amp; etc.).
    """
    if not isinstance(markup, str) or not markup:
        return []
    out = []
    for raw in _BING_QUERY_RE.findall(markup):
        text = _html.unescape(raw).strip()
        if text:
            out.append(text)
    return out


def fetch_one(query, hl="", gl="", source="google"):
    """Fetch suggestions for a single seed from one source. Returns (list, result_dict)."""
    url = build_query(query, hl=hl, gl=gl, source=source)
    if source == "bing":
        # Bing 返回 HTML 片段（无 JSON 端点）；get_text 同样走
        # _http 的缓存/退避路径。
        r = _http.get_text(url, cache_connector=CACHE_CONNECTOR)
        return parse_bing_suggestions(r.get("text", "")), r
    # The endpoint serves JSON but often labels it text/javascript; get_json
    # parses the body regardless of the declared content type.
    r = _http.get_json(url, cache_connector=CACHE_CONNECTOR)
    return parse_suggestions(r.get("json")), r


def expand_seeds(seed):
    """Yield the seed plus '<seed> a' .. '<seed> z' for broader harvesting."""
    yield seed
    for ch in string.ascii_lowercase:
        yield "%s %s" % (seed, ch)


def suggest(query, hl="", gl="", expand=False, sleep=EXPAND_SLEEP_SECONDS,
            log=sys.stderr, sources=DEFAULT_SOURCES):
    """Return de-duplicated suggestions for a query across all sources.

    Order is preserved by first appearance (Google first, then Bing, then
    DDG per ``sources``). Never raises for HTTP errors; an error on any
    single sub-query/source is recorded but does not abort the run.
    ``status`` is 2xx when ANY source succeeded — one blocked source must
    not fail a run that got data from another.
    """
    seen = []
    seen_set = set()
    errors = []
    statuses = []  # 每次子请求的 status，成功判据看全体
    seeds = list(expand_seeds(query)) if expand else [query]
    requests = [(seed, source) for seed in seeds for source in sources]

    for i, (seed, source) in enumerate(requests):
        try:
            items, r = fetch_one(seed, hl=hl, gl=gl, source=source)
        except Exception as exc:  # 单源故障不中断整体（与旧行为一致）
            errors.append({
                "seed": seed, "source": source,
                "error": str(exc), "status": None,
            })
            items, r = [], {"status": None, "error": str(exc)}
        st = r.get("status")
        if isinstance(st, int):
            statuses.append(st)
        if r.get("error"):
            errors.append({
                "seed": seed, "source": source,
                "error": r["error"], "status": st,
            })
        for s in items:
            key = s.lower()
            if key not in seen_set:
                seen_set.add(key)
                seen.append(s)
        # Sleep between calls in expand/multi-source mode, but not after the
        # final one.
        if len(requests) > 1 and sleep and i < len(requests) - 1:
            time.sleep(sleep)

    # 任一源 2xx 即成功；全失败才用第一个非 2xx（或 0/None）如实上报。
    success = [s for s in statuses if 200 <= s < 300]
    if success:
        status = success[0]
    elif statuses:
        status = next((s for s in statuses if not 200 <= s < 300), statuses[0])
    else:
        status = None

    return {
        "query": query,
        "hl": hl or None,
        "gl": gl or None,
        "expanded": bool(expand),
        "sources": list(sources),
        "seeds_queried": len(seeds),
        "requests_made": len(requests),
        "status": status,
        "count": len(seen),
        "suggestions": seen,
        "errors": errors,
    }


def build_parser():
    p = argparse.ArgumentParser(
        prog="suggest.py",
        description="Keyword ideas from Google/Bing/DuckDuckGo autocomplete "
                    "(UNOFFICIAL endpoints — see the runtime warning).",
        epilog='Example: python3 suggest.py "seo audit" --hl en --gl US --expand',
    )
    p.add_argument("query", help="Seed query to autocomplete.")
    p.add_argument("--hl", default="", help="UI language code, e.g. en.")
    p.add_argument("--gl", default="", help="Country code, e.g. US.")
    p.add_argument("--expand", action="store_true",
                   help="Also query '<seed> a' .. '<seed> z' for more ideas.")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    # Always surface the unofficial-endpoint warning on stderr (keeps stdout
    # clean JSON for piping).
    print(WARNING_TEXT, file=sys.stderr)

    result = suggest(args.query, hl=args.hl, gl=args.gl, expand=args.expand)
    print(json.dumps(result, indent=2, ensure_ascii=False))

    status = result["status"]
    # A non-2xx HTTP status (403/429/500) with no suggestions is a failure, not a
    # clean empty result — it must not exit 0.
    http_err = isinstance(status, int) and not (200 <= status < 300)
    if http_err or (status in (0, None) and not result["suggestions"]):
        print("error: no suggestions returned (status %s — endpoints blocked, "
              "rate-limited, or empty)" % status, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
