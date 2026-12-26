import difflib
import html
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request


ALLOWED_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})
VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_SEARCH_PAGE_BYTES = 2 * 1024 * 1024
MAX_RENDERED_VIDEOS = 30
SEARCH_TIMEOUT_SECONDS = 4.0


class _YouTubeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            parsed = urllib.parse.urlsplit(newurl)
            port = parsed.port
        except ValueError:
            return None
        if (
            parsed.scheme.lower() != "https"
            or (parsed.hostname or "").lower() not in {"youtube.com", "www.youtube.com"}
            or parsed.username is not None
            or parsed.password is not None
            or (port is not None and port != 443)
        ):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_video_url(video_id, position_seconds=None):
    if not isinstance(video_id, str) or not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("identificador de video invalido")
    if position_seconds is not None and (
        not isinstance(position_seconds, int)
        or isinstance(position_seconds, bool)
        or position_seconds < 0
        or position_seconds > 86400
    ):
        raise ValueError("posicao invalida")
    query = {"v": video_id}
    if position_seconds is not None:
        query["t"] = f"{position_seconds}s"
    return "https://www.youtube.com/watch?" + urllib.parse.urlencode(query)


def _video_id_from_url(url):
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in ALLOWED_YOUTUBE_HOSTS:
        return None
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/", 1)[0]
    elif parsed.path.lower() == "/watch":
        video_id = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = parsed.path.strip("/").split("/")
        video_id = parts[1] if len(parts) == 2 and parts[0].lower() in ("live", "shorts", "embed") else ""
    return video_id if VIDEO_ID_PATTERN.fullmatch(video_id) else None


def apply_youtube_timestamp(url, seconds):
    if (
        not isinstance(seconds, int)
        or isinstance(seconds, bool)
        or seconds < 0
        or seconds > 86400
    ):
        return url, False
    if not _video_id_from_url(url):
        return url, False
    parsed = urllib.parse.urlsplit(url)
    query_items = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in ("t", "start")
    ]
    query_items.append(("t", f"{seconds}s"))
    query = urllib.parse.urlencode(query_items)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment)), True


def youtube_timestamp_seconds(url):
    video_id = _video_id_from_url(url)
    if not video_id:
        return None
    parsed = urllib.parse.urlsplit(url)
    values = urllib.parse.parse_qs(parsed.query)
    raw_time = (values.get("t") or values.get("start") or [""])[0]
    if raw_time.isdigit():
        seconds = int(raw_time)
    else:
        match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", raw_time.lower())
        if not match or not raw_time:
            return None
        hours, minutes, remainder = (int(value or 0) for value in match.groups())
        seconds = hours * 3600 + minutes * 60 + remainder
    return seconds if 0 <= seconds <= 86400 else None


def _fetch_search_page(title, channel, timeout=SEARCH_TIMEOUT_SECONDS):
    query = " ".join(part.strip() for part in (title, channel) if part and part.strip())
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html",
            "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        },
    )
    opener = urllib.request.build_opener(_YouTubeRedirectHandler())
    with opener.open(request, timeout=timeout) as response:
        final_url = urllib.parse.urlsplit(response.geturl())
        if final_url.scheme.lower() != "https" or (final_url.hostname or "").lower() not in {
            "youtube.com",
            "www.youtube.com",
        }:
            raise ValueError("redirecionamento fora do YouTube")
        page = response.read(MAX_SEARCH_PAGE_BYTES + 1)
    if len(page) > MAX_SEARCH_PAGE_BYTES:
        return ""
    return page.decode("utf-8", errors="replace")


def _runs_text(value):
    if not isinstance(value, dict):
        return ""
    simple = value.get("simpleText")
    if isinstance(simple, str):
        return html.unescape(simple)
    runs = value.get("runs")
    if isinstance(runs, list):
        return html.unescape("".join(
            run.get("text", "")
            for run in runs
            if isinstance(run, dict) and isinstance(run.get("text"), str)
        ))
    return ""


def _extract_video_renderers(page):
    results = []
    seen_ids = set()
    for match in re.finditer(r"\bytInitialData\s*=\s*", page):
        try:
            data, _ = json.JSONDecoder().raw_decode(page[match.end():])
        except json.JSONDecodeError:
            continue
        stack = [data]
        inspected = 0
        while stack and inspected < 100000 and len(results) < MAX_RENDERED_VIDEOS:
            item = stack.pop()
            inspected += 1
            if isinstance(item, dict):
                renderer = item.get("videoRenderer")
                if isinstance(renderer, dict):
                    video_id = renderer.get("videoId")
                    title = _runs_text(renderer.get("title"))
                    channel = ""
                    for field in ("ownerText", "longBylineText", "shortBylineText"):
                        channel = _runs_text(renderer.get(field))
                        if channel:
                            break
                    if (
                        isinstance(video_id, str)
                        and VIDEO_ID_PATTERN.fullmatch(video_id)
                        and video_id not in seen_ids
                        and title
                    ):
                        seen_ids.add(video_id)
                        results.append({"video_id": video_id, "title": title, "channel": channel})
                stack.extend(reversed(list(item.values())))
            elif isinstance(item, list):
                stack.extend(reversed(item))
        if results:
            return results
    return results


def _normalize_text(value):
    decomposed = unicodedata.normalize("NFKD", value)
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    folded = without_accents.casefold()
    return " ".join(
        "".join(char if char.isalnum() else " " for char in folded).split()
    )


def _text_similarity(query, candidate):
    normalized_query = _normalize_text(query)
    normalized_candidate = _normalize_text(candidate)
    query_tokens = set(normalized_query.split())
    if not query_tokens or not normalized_candidate:
        return 0.0
    candidate_tokens = set(normalized_candidate.split())
    token_coverage = len(query_tokens & candidate_tokens) / len(query_tokens)
    sequence_ratio = difflib.SequenceMatcher(None, normalized_query, normalized_candidate).ratio()
    return token_coverage * 0.75 + sequence_ratio * 0.25


def resolve_youtube_video(title, channel):
    try:
        page = _fetch_search_page(title, channel)
    except (OSError, urllib.error.URLError, ValueError):
        return None, "indisponivel"

    videos = _extract_video_renderers(page)
    if not videos:
        return None, "sem_resultados"

    ranked = []
    for video in videos:
        title_score = _text_similarity(title, video["title"])
        channel_score = _text_similarity(channel, video["channel"]) if channel else 1.0
        score = title_score * 0.7 + channel_score * 0.3 if channel else title_score
        ranked.append((score, title_score, channel_score, video))
    ranked.sort(key=lambda item: item[0], reverse=True)

    best_score, title_score, channel_score, best = ranked[0]
    ambiguous = title_score < 0.75 or (channel and channel_score < 0.6)
    if len(ranked) > 1:
        runner_up_score = ranked[1][0]
        ambiguous = ambiguous or (runner_up_score >= 0.65 and best_score - runner_up_score < 0.1)
    return {
        **best,
        "uncertain": bool(ambiguous),
    }, None
