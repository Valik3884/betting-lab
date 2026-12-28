"""Спільне: HTTP з кешем і повторами, час, нормалізація назв."""
import json, os, time, hashlib, re, unicodedata, urllib.request, urllib.error, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
UA = "Mozilla/5.0 (compatible; betting-lab/1.0)"


def utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def parse_utc(s):
    s = s.replace("Z", "+00:00")
    if re.match(r".*T\d\d:\d\d\+", s):  # ESPN: 2026-12-29T00:30+00:00 без секунд
        pass
    return dt.datetime.fromisoformat(s).astimezone(dt.timezone.utc)


def http_json(url, ttl=3600, headers=None, retries=3, raw=False):
    """GET з дисковим кешем (ttl секунд). Ключі API у кеш-ключ не потрапляють як текст — лише хеш URL."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + (".txt" if raw else ".json"))
    if ttl and os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        with open(path, encoding="utf-8") as f:
            return f.read() if raw else json.load(f)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8", "replace")
            data = body if raw else json.loads(body)
            if ttl:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(body)
            return data
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (400, 401, 403, 404, 422):
                break
        except Exception as e:  # мережа, таймаут, невалідний JSON
            last = e
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"GET не вдався: {safe_url(url)} ({last})")


def safe_url(url):
    return re.sub(r"(apiKey|api_key|key)=[^&]+", r"\1=***", url)


def norm(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\b(fc|afc|cf|sc|ac|as|ss|ssc|us|rc|club|de|the)\b", " ", s)
    return " ".join(s.split())


def name_sim(a, b):
    """Схожість назв 0..1: спільні токени + збіг префіксів (Man Utd ~ Manchester United)."""
    ta, tb = norm(a).split(), norm(b).split()
    if not ta or not tb:
        return 0.0
    if norm(a) == norm(b):
        return 1.0
    hit = 0
    for x in ta:
        if any(x == y or (len(x) >= 3 and (y.startswith(x) or x.startswith(y))) for y in tb):
            hit += 1
    return hit / max(len(ta), len(tb))


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
