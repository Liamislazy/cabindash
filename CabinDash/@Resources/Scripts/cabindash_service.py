#!/usr/bin/env python3
"""CabinDash local background daemon for Rainmeter GitHub, Kaggle, and Colab widgets."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import datetime as dt
import html as html_lib
import http.cookiejar
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
RESOURCES_DIR = SCRIPT_DIR.parent
DATA_DIR = RESOURCES_DIR / "Data"
CONFIG_PATH = RESOURCES_DIR / "config.json"
THEME_PATH = RESOURCES_DIR / "Theme.inc"
GITHUB_TSV = DATA_DIR / "github_state.tsv"
KAGGLE_TSV = DATA_DIR / "kaggle_state.tsv"
KAGGLE_RANK_HISTORY = DATA_DIR / "kaggle_rank_history.json"
NOTEBOOKS_TSV = DATA_DIR / "notebooks_state.tsv"
LOG_PATH = DATA_DIR / "service.log"

DEFAULT_CONFIG: dict[str, Any] = {
    "github_username": "",
    "github_token": "",
    "kaggle_username": "",
    "kaggle_key": "",
    "refresh_github_sec": 180,
    "refresh_kaggle_sec": 45,
    "notify_kaggle": True,
    "notify_colab": True,
    "toggle_hotkey": "Ctrl+Alt+H",
    "port": 47831,
}

STATUS_PRIORITY = {
    "running": 0,
    "queued": 1,
    "error": 2,
    "finished": 3,
    "idle": 4,
}

BADGE_MAP = {
    "running": "RUNNING",
    "queued": "QUEUED",
    "finished": "DONE",
    "error": "ERROR",
    "idle": "IDLE",
}

EVENT_BADGES = {
    "PushEvent": "PUSH",
    "PullRequestEvent": "PR",
    "IssuesEvent": "ISSUE",
    "IssueCommentEvent": "CMNT",
    "CreateEvent": "NEW",
    "DeleteEvent": "DEL",
    "WatchEvent": "STAR",
    "ForkEvent": "FORK",
    "ReleaseEvent": "REL",
    "PullRequestReviewEvent": "REV",
    "CommitCommentEvent": "CMNT",
}

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
log_lock = threading.Lock()


def log(msg: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    with log_lock:
        try:
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > 250_000:
                tail = LOG_PATH.read_text(encoding="utf-8", errors="ignore")[-80_000:]
                LOG_PATH.write_text(tail, encoding="utf-8")
            with LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass


_ASCII_MAP = str.maketrans(
    {
        "\u00b7": "|",
        "\u2022": "|",
        "\u2026": "...",
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2192": "->",
        "\u25b2": "+",
        "\u25bc": "-",
        "\u25cf": "",
        "\u25cb": "",
        "\u25f7": "",
        "\u2713": "",
        "\u2715": "",
    }
)


def to_rm_ascii(text: str) -> str:
    return text.translate(_ASCII_MAP).encode("ascii", errors="ignore").decode("ascii")


def sanitize(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = to_rm_ascii(s)
    return re.sub(r"\s+", " ", s).strip()


def truncate(text: str, limit: int) -> str:
    text = sanitize(text)
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 3)].rstrip() + "..."


file_write_lock = threading.Lock()


def atomic_write_text(path: Path, content: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with file_write_lock:
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.{time.time_ns()}.tmp")
        try:
            tmp.write_text(content, encoding="utf-8", newline="\n")
            last_exc: OSError | None = None
            for attempt in range(8):
                try:
                    os.replace(tmp, path)
                    return
                except (PermissionError, OSError) as exc:
                    last_exc = exc
                    if attempt < 7:
                        time.sleep(0.04)
            if last_exc is not None:
                raise last_exc
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def relative_time(iso_or_ts: str | float | None) -> str:
    if iso_or_ts is None or iso_or_ts == "":
        return ""
    try:
        if isinstance(iso_or_ts, (int, float)):
            then = float(iso_or_ts)
        else:
            s = str(iso_or_ts).strip()
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            then = dt.datetime.fromisoformat(s).timestamp()
    except Exception:
        return ""
    delta = max(0, int(time.time() - then))
    if delta < 45:
        return "now"
    if delta < 3600:
        return f"{delta // 60}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    if delta < 86400 * 30:
        return f"{delta // 86400}d ago"
    return f"{delta // (86400 * 30)}mo ago"


def parse_iso_ts(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if not val:
        return 0.0
    try:
        s = str(val).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return dt.datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def format_duration(sec: float | int | None) -> str:
    if sec is None or sec <= 0:
        return ""
    total = int(sec)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        m, s = divmod(total, 60)
        return f"{m}m {s:02d}s"
    h, rem = divmod(total, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m"


def send_toast(title: str, body: str) -> None:
    if os.name != "nt":
        return
    try:
        t_xml = html_lib.escape(sanitize(title)[:120])
        b_xml = html_lib.escape(sanitize(body)[:220])
        ps = f"""
$ErrorActionPreference = 'SilentlyContinue'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text>{t_xml}</text><text>{b_xml}</text></binding></visual></toast>')
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$appId = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
"""
        encoded = base64.b64encode(ps.encode("utf-16le")).decode("ascii")
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log(f"Toast sent: {title} | {body}")
    except Exception as exc:
        log(f"Toast error: {exc}")


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as exc:
            log(f"Failed to read config.json: {exc}")
    return cfg


def http_get_json(url: str, headers: dict[str, str], timeout: int = 12) -> Any:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 12) -> Any:
    data = json.dumps(payload).encode("utf-8")
    hdrs = dict(headers)
    hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def resolve_kaggle_creds(cfg: dict[str, Any]) -> tuple[str, str]:
    user = sanitize(cfg.get("kaggle_username", ""))
    key = sanitize(cfg.get("kaggle_key", ""))
    if key:
        return user, key

    for p in (Path.home() / ".kaggle" / "kaggle.json", Path.home() / ".config" / "kaggle" / "kaggle.json"):
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                u = sanitize(data.get("username", ""))
                k = sanitize(data.get("key", ""))
                if k:
                    return u, k
            except Exception as exc:
                log(f"Failed reading {p}: {exc}")

    env_token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    env_user = os.environ.get("KAGGLE_USERNAME", "").strip()
    env_key = os.environ.get("KAGGLE_KEY", "").strip()
    if env_token:
        return env_user, env_token
    if env_key:
        return env_user, env_key
    return "", ""


def build_kaggle_headers(username: str, key: str) -> dict[str, str]:
    headers = {"User-Agent": "CabinDash/1.0", "Accept": "application/json"}
    if key.startswith("KGAT_"):
        headers["Authorization"] = f"Bearer {key}"
    else:
        token = base64.b64encode(f"{username}:{key}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    return headers


def normalize_kaggle_status(raw: Any) -> str:
    if raw is None:
        return "idle"
    s = str(raw).strip().lower()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    if "running" in s:
        return "running"
    if "queued" in s or "pending" in s:
        return "queued"
    if "complete" in s:
        return "finished"
    if "error" in s or "fail" in s:
        return "error"
    if "cancel" in s:
        return "idle"
    return "idle"


def fetch_github_data(username: str, token: str) -> dict[str, Any]:
    username = sanitize(username)
    if not username:
        return {
            "ok": False,
            "user": "unconfigured",
            "repos": 0,
            "followers": 0,
            "total_year": 0,
            "streak": 0,
            "today": 0,
            "status": "Set username in Setup",
            "heatmap": [0] * 126,
            "activities": [],
        }

    headers = {
        "User-Agent": "CabinDash/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    profile = http_get_json(f"https://api.github.com/users/{urllib.parse.quote(username)}", headers)
    repos = int(profile.get("public_repos", 0) or 0)
    followers = int(profile.get("followers", 0) or 0)

    ev_path = "events" if token else "events/public"
    events_url = f"https://api.github.com/users/{urllib.parse.quote(username)}/{ev_path}?per_page=15"
    try:
        events = http_get_json(events_url, headers)
        if not isinstance(events, list):
            events = []
    except Exception as exc:
        log(f"GitHub events error: {exc}")
        events = []

    activities: list[dict[str, str]] = []
    for ev in events:
        if len(activities) >= 4:
            break
        ev_type = str(ev.get("type", ""))
        badge = EVENT_BADGES.get(ev_type, ev_type.replace("Event", "")[:4].upper() or "ACT")
        repo_full = str((ev.get("repo") or {}).get("name", ""))
        repo_short = repo_full.split("/", 1)[-1] if "/" in repo_full else repo_full
        payload = ev.get("payload") or {}
        rel = relative_time(ev.get("created_at"))
        url = f"https://github.com/{repo_full}" if repo_full else f"https://github.com/{username}"
        title = repo_short or username
        subtitle = ev_type.replace("Event", "")

        if ev_type == "PushEvent":
            commits = payload.get("commits") or []
            ref = str(payload.get("ref", "")).replace("refs/heads/", "")
            if commits:
                msg = str(commits[-1].get("message", "")).splitlines()[0]
                title = f"{repo_short}: {msg}"
                subtitle = f"{len(commits)} commit{'s' if len(commits) != 1 else ''} | {ref}" if ref else f"{len(commits)} commit(s)"
            else:
                size = payload.get("size") or payload.get("distinct_size") or 0
                title = f"Pushed to {repo_short}"
                subtitle = f"{ref or 'main'}" + (f" | {size} commit(s)" if size else "")
            if payload.get("head"):
                url = f"https://github.com/{repo_full}/commit/{payload['head']}"
        elif ev_type == "PullRequestEvent":
            pr = payload.get("pull_request") or {}
            action = str(payload.get("action", "updated"))
            title = pr.get("title") or f"PR #{payload.get('number', '')} in {repo_short}"
            subtitle = f"{action} | {repo_short}"
            if pr.get("html_url"):
                url = pr["html_url"]
        elif ev_type == "IssuesEvent":
            issue = payload.get("issue") or {}
            action = str(payload.get("action", "updated"))
            title = issue.get("title") or f"Issue in {repo_short}"
            subtitle = f"{action} | {repo_short}"
            if issue.get("html_url"):
                url = issue["html_url"]
        elif ev_type == "IssueCommentEvent":
            issue = payload.get("issue") or {}
            title = issue.get("title") or f"Comment on {repo_short}"
            subtitle = f"commented | {repo_short}"
            if (payload.get("comment") or {}).get("html_url"):
                url = payload["comment"]["html_url"]
        elif ev_type == "CreateEvent":
            ref_type = str(payload.get("ref_type", "repo"))
            ref = str(payload.get("ref") or "")
            title = f"Created {ref_type}" + (f" {ref}" if ref else "")
            subtitle = repo_short
        elif ev_type == "WatchEvent":
            title = f"Starred {repo_full}"
            subtitle = "repository"
        elif ev_type == "ForkEvent":
            forkee = (payload.get("forkee") or {}).get("full_name", repo_short)
            title = f"Forked {repo_short}"
            subtitle = f"-> {forkee}"
        elif ev_type == "ReleaseEvent":
            rel_obj = payload.get("release") or {}
            title = rel_obj.get("name") or rel_obj.get("tag_name") or f"Release in {repo_short}"
            subtitle = f"released | {repo_short}"
            if rel_obj.get("html_url"):
                url = rel_obj["html_url"]

        activities.append(
            {
                "badge": truncate(badge, 6),
                "title": truncate(title, 34),
                "subtitle": truncate(subtitle, 34),
                "rel": rel,
                "url": url,
            }
        )

    total_year = 0
    heatmap_days: list[tuple[dt.date, int, int]] = []  # (date, level 0..4, count)

    # Try GraphQL first when token is provided
    if token:
        try:
            gql_query = {
                "query": (
                    "query($login:String!) { user(login:$login) { "
                    "contributionsCollection { contributionCalendar { "
                    "totalContributions weeks { contributionDays { date contributionCount contributionLevel } } "
                    "} } } }"
                ),
                "variables": {"login": username},
            }
            gql_res = http_post_json("https://api.github.com/graphql", gql_query, headers)
            cal = (((gql_res.get("data") or {}).get("user") or {}).get("contributionsCollection") or {}).get(
                "contributionCalendar"
            )
            if cal:
                total_year = int(cal.get("totalContributions", 0) or 0)
                lvl_map = {
                    "NONE": 0,
                    "FIRST_QUARTILE": 1,
                    "SECOND_QUARTILE": 2,
                    "THIRD_QUARTILE": 3,
                    "FOURTH_QUARTILE": 4,
                }
                for wk in cal.get("weeks", []):
                    for d in wk.get("contributionDays", []):
                        parsed_d = dt.date.fromisoformat(d["date"])
                        lvl = lvl_map.get(str(d.get("contributionLevel", "NONE")), 0)
                        cnt = int(d.get("contributionCount", 0) or 0)
                        heatmap_days.append((parsed_d, lvl, cnt))
        except Exception as exc:
            log(f"GitHub GraphQL fallback to HTML: {exc}")
            heatmap_days = []

    if not heatmap_days:
        try:
            req = urllib.request.Request(
                f"https://github.com/users/{urllib.parse.quote(username)}/contributions",
                headers={"User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                page = resp.read().decode("utf-8", errors="replace")

            total_m = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", page)
            if total_m:
                total_year = int(total_m.group(1).replace(",", ""))

            # Parse tooltip counts keyed by component id
            counts_by_id: dict[str, int] = {}
            for m in re.finditer(r'for="(contribution-day-component-[^"]+)"[^>]*>([^<]+)</tool-tip>', page):
                comp_id, tip_txt = m.group(1), m.group(2).strip()
                if tip_txt.lower().startswith("no contribution"):
                    counts_by_id[comp_id] = 0
                else:
                    nm = re.search(r"(\d+)\s+contribution", tip_txt)
                    if nm:
                        counts_by_id[comp_id] = int(nm.group(1))

            parsed_cells: dict[str, tuple[dt.date, int, int]] = {}
            for tag_m in re.finditer(r"<td\b[^>]*ContributionCalendar-day[^>]*>", page):
                tag = tag_m.group(0)
                dm = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
                lm = re.search(r'data-level="(\d)"', tag)
                if not dm or not lm:
                    continue
                d_str = dm.group(1)
                lvl = max(0, min(4, int(lm.group(1))))
                idm = re.search(r'id="(contribution-day-component-[^"]+)"', tag)
                cnt = counts_by_id.get(idm.group(1), lvl if lvl > 0 else 0) if idm else (lvl if lvl > 0 else 0)
                parsed_cells[d_str] = (dt.date.fromisoformat(d_str), lvl, cnt)

            if not parsed_cells:
                for dm, lm in re.findall(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"', page):
                    lvl = max(0, min(4, int(lm)))
                    parsed_cells[dm] = (dt.date.fromisoformat(dm), lvl, lvl)

            heatmap_days = sorted(parsed_cells.values(), key=lambda x: x[0])
        except Exception as exc:
            log(f"GitHub contributions HTML error: {exc}")

    # Align heatmap to 18 full weeks (Sun=0 .. Sat=6), padding trailing future days of current week with 0
    heatmap_126 = [0] * 126
    today_date = dt.date.today()
    streak = 0
    today_val = "0"

    if heatmap_days:
        day_map = {d: (lvl, cnt) for d, lvl, cnt in heatmap_days}
        last_d = heatmap_days[-1][0]
        # Today's value
        if today_date in day_map:
            t_lvl, t_cnt = day_map[today_date]
            today_val = str(t_cnt) if t_cnt > 0 or t_lvl == 0 else f"L{t_lvl}"
        else:
            last_lvl, last_cnt = day_map[last_d]
            today_val = str(last_cnt) if (today_date - last_d).days == 0 else "0"

        # Current streak (ending today, or yesterday if today has 0)
        cursor = today_date
        if cursor not in day_map or day_map[cursor][0] == 0:
            cursor = today_date - dt.timedelta(days=1)
        while cursor in day_map and day_map[cursor][0] > 0:
            streak += 1
            cursor -= dt.timedelta(days=1)

        # Pad to Saturday of the latest week
        wd_sun0 = (last_d.weekday() + 1) % 7  # Sun=0..Sat=6
        pad_after = 6 - wd_sun0
        padded_end = last_d + dt.timedelta(days=pad_after)
        start_d = padded_end - dt.timedelta(days=125)
        heatmap_126 = []
        for i in range(126):
            cur = start_d + dt.timedelta(days=i)
            lvl = day_map[cur][0] if cur in day_map else 0
            heatmap_126.append(lvl)

    return {
        "ok": True,
        "user": username,
        "repos": repos,
        "followers": followers,
        "total_year": total_year,
        "streak": streak,
        "today": today_val,
        "status": "ok",
        "heatmap": heatmap_126,
        "activities": activities,
    }


def fetch_kaggle_data(username: str, key: str) -> dict[str, Any]:
    if not key:
        return {
            "configured": False,
            "summary": "Not connected | Add key in Setup",
            "items": [],
        }
    headers = build_kaggle_headers(username, key)
    kernels: list[Any] = []
    q_user = urllib.parse.quote(username) if username else ""

    if q_user:
        try:
            res = http_get_json(f"https://www.kaggle.com/api/v1/kernels/list?user={q_user}&sortBy=dateRun&pageSize=8", headers)
            if isinstance(res, list):
                kernels = res
        except urllib.error.HTTPError as exc:
            log(f"Kaggle kernels user={username} HTTP {exc.code}: {exc.reason}")
            if exc.code in (401, 403):
                return {
                    "configured": True,
                    "error": f"Auth failed (HTTP {exc.code})",
                    "summary": f"Auth error (HTTP {exc.code})",
                    "items": [],
                }
        except Exception as exc:
            log(f"Kaggle kernels user={username} error: {exc}")
    else:
        try:
            res = http_get_json("https://www.kaggle.com/api/v1/kernels/list?mine=true&sortBy=dateRun&pageSize=8", headers)
            if isinstance(res, list):
                kernels = res
        except urllib.error.HTTPError as exc:
            log(f"Kaggle kernels mine=true HTTP {exc.code}: {exc.reason}")
            if exc.code in (401, 403):
                return {
                    "configured": True,
                    "error": f"Auth failed (HTTP {exc.code})",
                    "summary": f"Auth error (HTTP {exc.code})",
                    "items": [],
                }
        except Exception as exc:
            log(f"Kaggle kernels error: {exc}")

    ds_count = 0
    try:
        ds_url = (
            f"https://www.kaggle.com/api/v1/datasets/list?user={q_user}&pageSize=5"
            if q_user
            else "https://www.kaggle.com/api/v1/datasets/list?mine=true&sortBy=updated&pageSize=5"
        )
        ds_res = http_get_json(ds_url, headers)
        if isinstance(ds_res, list):
            ds_count = len(ds_res)
    except Exception as exc:
        log(f"Kaggle datasets error: {exc}")

    items: list[dict[str, Any]] = []
    for idx, k in enumerate(kernels[:6]):
        if not isinstance(k, dict):
            continue
        ref = str(k.get("ref", "")).strip()
        title = str(k.get("title") or ref.split("/", 1)[-1] or "Untitled Notebook")
        last_run = k.get("lastRunTime") or k.get("last_run_time") or ""
        sort_ts = parse_iso_ts(last_run)
        url = f"https://www.kaggle.com/code/{ref}" if ref else "https://www.kaggle.com/code"
        status = "idle"
        err_msg = ""

        if idx < 5 and "/" in ref:
            owner, slug = ref.split("/", 1)
            try:
                st_url = (
                    "https://www.kaggle.com/api/v1/kernels/status"
                    f"?userName={urllib.parse.quote(owner)}&kernelSlug={urllib.parse.quote(slug)}"
                )
                st_res = http_get_json(st_url, headers)
                if isinstance(st_res, dict):
                    status = normalize_kaggle_status(st_res.get("status"))
                    err_msg = sanitize(st_res.get("failureMessage") or st_res.get("failure_message") or "")
            except Exception as exc:
                log(f"Kaggle status error for {ref}: {exc}")

        rel = relative_time(last_run)
        sub_parts = []
        if status == "error" and err_msg:
            sub_parts.append(truncate(err_msg, 28))
        else:
            if k.get("language"):
                sub_parts.append(str(k["language"]).capitalize())
            if rel:
                sub_parts.append(rel)
            if k.get("totalVotes"):
                sub_parts.append(f"+{k['totalVotes']}v")
        subtitle = " | ".join(sub_parts) if sub_parts else (ref or "Kaggle kernel")

        items.append(
            {
                "id": f"kaggle:{ref or title}",
                "platform": "KAGGLE",
                "status": status,
                "title": truncate(title, 29),
                "subtitle": truncate(subtitle, 36),
                "badge_text": BADGE_MAP.get(status, "IDLE"),
                "url": url,
                "sort_ts": sort_ts,
                "raw_title": title,
            }
        )

    nb_count = len(kernels)
    summary = f"{nb_count} notebook{'s' if nb_count != 1 else ''}"
    if ds_count:
        summary += f" | {ds_count} dataset{'s' if ds_count != 1 else ''}"
    return {
        "configured": True,
        "summary": summary,
        "items": items,
    }


def _load_rank_history() -> dict[str, dict[str, Any]]:
    if not KAGGLE_RANK_HISTORY.exists():
        return {}
    try:
        data = json.loads(KAGGLE_RANK_HISTORY.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_rank_history(hist: dict[str, dict[str, Any]]) -> None:
    atomic_write_text(KAGGLE_RANK_HISTORY, json.dumps(hist, indent=2) + "\n")


def update_rank_history(competitions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hist = _load_rank_history()
    today = dt.date.today().isoformat()
    now_ts = int(time.time())
    changed = False

    for comp in competitions:
        slug = comp["slug"]
        rank = int(comp["rank"])
        if slug not in hist or not isinstance(hist[slug], dict):
            hist[slug] = {
                "baseline_date": today,
                "baseline_rank": rank,
                "last_rank": rank,
                "prev_distinct_rank": rank,
                "delta": 0,
                "updated_at": now_ts,
            }
            delta = 0
            changed = True
        else:
            entry = hist[slug]
            if entry.get("baseline_date") != today:
                entry["baseline_rank"] = int(entry.get("last_rank", rank))
                entry["baseline_date"] = today
                changed = True
            baseline_rank = int(entry.get("baseline_rank", rank))
            delta = baseline_rank - rank
            last_rank = int(entry.get("last_rank", rank))
            if rank != last_rank:
                entry["prev_distinct_rank"] = last_rank
                entry["last_rank"] = rank
                changed = True
            if int(entry.get("delta", 0)) != delta:
                entry["delta"] = delta
                changed = True
            entry["updated_at"] = now_ts

        if delta > 0:
            comp["delta_str"] = f"+{delta}"
            comp["delta_dir"] = "up"
        elif delta < 0:
            comp["delta_str"] = f"{delta}"
            comp["delta_dir"] = "down"
        else:
            comp["delta_str"] = "--"
            comp["delta_dir"] = "flat"

    if changed or not KAGGLE_RANK_HISTORY.exists():
        _save_rank_history(hist)
    return competitions


MEDAL_SEGMENTS = {
    "HOST_SEGMENT_FEATURED",
    "HOST_SEGMENT_RESEARCH",
    "HOST_SEGMENT_RECRUITMENT",
    "HOST_SEGMENT_MASTERS",
}


def compute_kaggle_medal(
    rank: int,
    team_count: int,
    host_segment: str,
    official_medal: str,
    is_active: bool,
) -> str:
    om = str(official_medal or "").upper()
    for m in ("GOLD", "SILVER", "BRONZE"):
        if m in om:
            return m.lower()
    if not is_active or host_segment not in MEDAL_SEGMENTS or rank <= 0 or team_count <= 0:
        return "none"

    tc = team_count
    if tc < 100:
        gold = int(tc * 0.10)
        silver = int(tc * 0.20)
        bronze = int(tc * 0.40)
    elif tc < 250:
        gold = 10
        silver = int(tc * 0.20)
        bronze = int(tc * 0.40)
    elif tc < 1000:
        gold = 10 + int(tc * 0.002)
        silver = 50
        bronze = 100
    else:
        gold = 10 + int(tc * 0.002)
        silver = int(tc * 0.05)
        bronze = int(tc * 0.10)

    if gold > 0 and rank <= gold:
        return "gold"
    if silver > 0 and rank <= silver:
        return "silver"
    if bronze > 0 and rank <= bronze:
        return "bronze"
    return "none"


def _map_kaggle_level(count: int) -> int:
    if count <= 0:
        return 0
    if count <= 2:
        return 1
    if count <= 5:
        return 2
    if count <= 9:
        return 3
    return 4


def fetch_kaggle_profile_and_ranks(username: str) -> dict[str, Any]:
    username = sanitize(username)
    if not username:
        return {
            "ok": False,
            "user": "unconfigured",
            "tier": "",
            "active_comps": 0,
            "total_comps": 0,
            "total_year": 0,
            "streak": 0,
            "best_rank_pct": "--",
            "best_rank_num": "--",
            "summary": "Set Kaggle username in Setup",
            "status": "Unconfigured",
            "heatmap": [0] * 126,
            "competitions": [],
        }

    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
    opener.open(urllib.request.Request(f"https://www.kaggle.com/{urllib.parse.quote(username)}", headers={"User-Agent": ua}), timeout=12)
    xsrf = next((c.value for c in cj if c.name == "XSRF-TOKEN"), "")

    def call_rpc(rpc_path: str, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            f"https://www.kaggle.com/api/i/{rpc_path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "User-Agent": ua,
                "Content-Type": "application/json",
                "X-Xsrf-Token": xsrf,
            },
            method="POST",
        )
        with opener.open(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    page_data = call_rpc("routing.RoutingService/GetPageDataByUrl", {"relativeUrl": f"/{username}"})
    up = page_data.get("userProfile") or {}
    user_id = int(up.get("userId") or 0)
    resolved_user = sanitize(up.get("userName") or username)
    tier_raw = sanitize(up.get("performanceTier") or "")
    tier = tier_raw.replace("_", " ").title() if tier_raw else ""
    total_active_comps = int(up.get("totalActiveCompetitions") or 0)
    total_comps = int(up.get("totalCompetitions") or 0)
    total_kernels = int(up.get("totalKernels") or 0)
    total_datasets = int(up.get("totalDatasets") or 0)

    # Activity calendar + streak
    act_data = call_rpc("users.ProfileService/GetUserActivity", {"userName": resolved_user})
    raw_acts = act_data.get("activities") or []
    daily_counts: dict[dt.date, int] = {}
    for entry in raw_acts:
        if not isinstance(entry, dict):
            continue
        ds = str(entry.get("date") or "")[:10]
        try:
            d = dt.date.fromisoformat(ds)
        except Exception:
            continue
        cnt = (
            int(entry.get("totalSubmissionsCount") or 0)
            + int(entry.get("totalScriptsCount") or 0)
            + int(entry.get("totalDatasetsCount") or 0)
            + int(entry.get("totalDiscussionsCount") or 0)
            + int(entry.get("totalModelsCount") or 0)
        )
        daily_counts[d] = daily_counts.get(d, 0) + cnt

    today_date = dt.date.today()
    cutoff_year = today_date - dt.timedelta(days=365)
    total_year = sum(v for d, v in daily_counts.items() if cutoff_year <= d <= today_date)

    streak = 0
    cursor = today_date
    if daily_counts.get(cursor, 0) <= 0:
        cursor = today_date - dt.timedelta(days=1)
    while daily_counts.get(cursor, 0) > 0:
        streak += 1
        cursor -= dt.timedelta(days=1)

    wd_sun0 = (today_date.weekday() + 1) % 7  # Sun=0..Sat=6
    padded_end = today_date + dt.timedelta(days=(6 - wd_sun0))
    start_d = padded_end - dt.timedelta(days=125)
    heatmap_126 = [_map_kaggle_level(daily_counts.get(start_d + dt.timedelta(days=i), 0)) for i in range(126)]

    # Competition rankings
    comps_parsed: list[dict[str, Any]] = []
    if user_id > 0:
        search_res = call_rpc(
            "search.SearchContentService/ListSearchContent",
            {
                "filters": {
                    "documentTypes": ["COMPETITION"],
                    "ownerUserId": user_id,
                    "competitionFilters": {
                        "role": "SEARCH_COMPETITIONS_ROLE_PARTICIPANT",
                    },
                },
                "competitionsOrderBy": "SEARCH_COMPETITIONS_ORDER_BY_LAST_SUBMISSION_DATE",
                "pageSize": 10,
            },
        )
        now_utc = dt.datetime.now(dt.timezone.utc)
        active_list: list[dict[str, Any]] = []
        ended_list: list[dict[str, Any]] = []
        for doc in (search_res.get("documents") or []):
            if not isinstance(doc, dict):
                continue
            cd = doc.get("competitionDocument") or {}
            rank = cd.get("teamRank")
            team_count = cd.get("teamCount")
            if rank is None or int(rank) <= 0:
                continue
            rank_int = int(rank)
            tc_int = int(team_count or 0)
            rel_url = sanitize((doc.get("enrichedInfo") or {}).get("url") or doc.get("url") or "")
            raw_slug = sanitize(doc.get("slug") or "")
            slug = raw_slug or (rel_url.rstrip("/").split("/")[-1] if rel_url else sanitize(doc.get("title") or "comp").lower())
            if rel_url.startswith("/"):
                full_url = f"https://www.kaggle.com{rel_url}"
            elif raw_slug:
                full_url = f"https://www.kaggle.com/competitions/{raw_slug}"
            else:
                full_url = rel_url or "https://www.kaggle.com/competitions"
            deadline_str = str(cd.get("deadline") or "")
            is_active = False
            dl_label = "Ended"
            if deadline_str:
                try:
                    dl_dt = dt.datetime.fromisoformat(deadline_str.replace("Z", "+00:00"))
                    secs_left = (dl_dt - now_utc).total_seconds()
                    if secs_left > 0:
                        is_active = True
                        days_left = max(1, int(secs_left // 86400))
                        dl_label = f"{days_left}d left"
                except Exception:
                    pass

            host_segment = sanitize(cd.get("hostSegment") or "")
            official_medal = sanitize(doc.get("medal") or "")
            medal = compute_kaggle_medal(rank_int, tc_int, host_segment, official_medal, is_active)

            pct = (rank_int / tc_int * 100.0) if tc_int > 0 else None
            sub_parts = []
            if medal != "none":
                sub_parts.append(medal.upper())
            if tc_int > 0:
                sub_parts.append(f"{tc_int:,}" if medal != "none" else f"of {tc_int:,}")
            if pct is not None:
                sub_parts.append(f"Top {pct:.1f}%")
            sub_parts.append(dl_label)

            item = {
                "slug": slug,
                "title": truncate(doc.get("title") or slug, 28),
                "rank": rank_int,
                "rank_str": f"#{rank_int}",
                "team_count": tc_int,
                "pct": pct,
                "is_active": is_active,
                "subtitle": truncate(" | ".join(sub_parts), 42),
                "url": full_url,
                "delta_str": "--",
                "delta_dir": "flat",
                "medal": medal,
            }
            if is_active:
                active_list.append(item)
            else:
                ended_list.append(item)

        comps_parsed = (active_list + ended_list)[:4]
        comps_parsed = update_rank_history(comps_parsed)

    pct_pool = [c for c in comps_parsed if c["is_active"] and c["pct"] is not None]
    if not pct_pool:
        pct_pool = [c for c in comps_parsed if c["pct"] is not None]
    if pct_pool:
        best_c = min(pct_pool, key=lambda c: float(c["pct"]))
        best_rank_pct = f"Top {best_c['pct']:.1f}%"
        best_rank_num = best_c["rank_str"]
    else:
        best_rank_pct = "--"
        best_rank_num = "--"

    nb_lbl = f"{total_kernels} notebook{'s' if total_kernels != 1 else ''}"
    ds_lbl = f"{total_datasets} dataset{'s' if total_datasets != 1 else ''}"
    return {
        "ok": True,
        "user": resolved_user,
        "tier": tier,
        "active_comps": total_active_comps,
        "total_comps": total_comps,
        "total_year": total_year,
        "streak": streak,
        "best_rank_pct": best_rank_pct,
        "best_rank_num": best_rank_num,
        "summary": f"{nb_lbl} | {ds_lbl}",
        "status": "ok",
        "heatmap": heatmap_126,
        "competitions": comps_parsed,
    }


def update_mond_accent() -> dict[str, Any]:
    r, g, b = 250, 126, 0
    if THEME_PATH.exists():
        txt = THEME_PATH.read_text(encoding="utf-8", errors="ignore")
        rm = re.search(r"(?m)^AccentR=(\d+)", txt)
        gm = re.search(r"(?m)^AccentG=(\d+)", txt)
        bm = re.search(r"(?m)^AccentB=(\d+)", txt)
        if rm and gm and bm:
            r, g, b = int(rm.group(1)), int(gm.group(1)), int(bm.group(1))

    mond_vars = RESOURCES_DIR.parent.parent / "Mond" / "@Resources" / "Variables.inc"
    if mond_vars.exists():
        mtxt = mond_vars.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"(?m)^Color2=", mtxt):
            mtxt = re.sub(r"(?m)^Color2=.*$", f"Color2={r},{g},{b}", mtxt)
        else:
            mtxt += f"\nColor2={r},{g},{b}\n"
        mond_vars.write_text(mtxt, encoding="utf-8")

    rm_exe = Path(r"C:\Program Files\Rainmeter\Rainmeter.exe")
    if rm_exe.exists():
        subprocess.Popen(
            [str(rm_exe), "!Refresh", r"Mond\Recycle Bin"],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return {"ok": True, "color": f"{r},{g},{b}"}


def get_rainmeter_exe() -> str:
    default_exe = r"C:\Program Files\Rainmeter\Rainmeter.exe"
    if THEME_PATH.exists():
        try:
            txt = THEME_PATH.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"(?m)^RainmeterExe=(.+)$", txt)
            if m:
                candidate = m.group(1).strip()
                if Path(candidate).exists():
                    return candidate
        except Exception:
            pass
    return default_exe


def toggle_rainmeter_visibility() -> bool:
    rm_exe = get_rainmeter_exe()
    if not Path(rm_exe).exists():
        log(f"Toggle visibility failed: Rainmeter not found at {rm_exe}")
        return False
    try:
        subprocess.Popen(
            [rm_exe, "!ToggleFadeGroup", "CabinDash"],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log("Toggled CabinDash visibility (!ToggleFadeGroup CabinDash)")
        return True
    except Exception as exc:
        log(f"Toggle visibility error: {exc}")
        return False


MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_USER_RELOAD = 0x0401
WM_QUIT = 0x0012
HOTKEY_ID = 1


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    s = sanitize(spec)
    if not s or s.lower() in ("none", "disabled", "off"):
        return None
    parts = [p.strip() for p in s.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key_tok = parts[-1].upper()
    for p in parts[:-1]:
        pu = p.upper()
        if pu in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif pu == "ALT":
            mods |= MOD_ALT
        elif pu == "SHIFT":
            mods |= MOD_SHIFT
        elif pu in ("WIN", "SUPER", "META"):
            mods |= MOD_WIN
        else:
            return None
    if mods == 0:
        return None

    vk: int | None = None
    if len(key_tok) == 1 and (("A" <= key_tok <= "Z") or ("0" <= key_tok <= "9")):
        vk = ord(key_tok)
    elif key_tok.startswith("F") and key_tok[1:].isdigit():
        fn = int(key_tok[1:])
        if 1 <= fn <= 12:
            vk = 0x70 + (fn - 1)
    elif key_tok == "SPACE":
        vk = 0x20
    elif key_tok == "TAB":
        vk = 0x09
    elif key_tok in ("`", "BACKTICK", "TILDE", "GRAVE"):
        vk = 0xC0

    if vk is None:
        return None
    return (mods | MOD_NOREPEAT, vk)


class HotkeyListener:
    def __init__(self) -> None:
        self.thread_id = 0
        self.hotkey_str = ""
        self.hotkey_active = False
        self.ready = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if os.name != "nt":
            return
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ready.wait(timeout=2.0)

    def trigger_reload(self) -> None:
        if os.name == "nt" and self.thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_USER_RELOAD, 0, 0)
            except Exception as exc:
                log(f"Hotkey reload post error: {exc}")

    def _apply_current(self) -> None:
        user32 = ctypes.windll.user32
        user32.UnregisterHotKey(None, HOTKEY_ID)
        cfg = load_config()
        spec = sanitize(cfg.get("toggle_hotkey", "Ctrl+Alt+H"))
        self.hotkey_str = spec or "Disabled"
        self.hotkey_active = False

        parsed = parse_hotkey(spec)
        if not parsed:
            log(f"Global hotkey disabled (spec={self.hotkey_str!r})")
            return
        mods, vk = parsed
        ok = bool(user32.RegisterHotKey(None, HOTKEY_ID, mods, vk))
        self.hotkey_active = ok
        if ok:
            log(f"Registered global hotkey: {self.hotkey_str}")
        else:
            log(f"Failed to register global hotkey: {self.hotkey_str} (winerr={ctypes.GetLastError()})")

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self.thread_id = int(kernel32.GetCurrentThreadId())
        # Ensure thread message queue exists before RegisterHotKey / PostThreadMessageW
        msg = ctypes.wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._apply_current()
        self.ready.set()

        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0 or msg.message == WM_QUIT:
                break
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                toggle_rainmeter_visibility()
            elif msg.message == WM_USER_RELOAD:
                self._apply_current()

        user32.UnregisterHotKey(None, HOTKEY_ID)


HOTKEY = HotkeyListener()


class CabinDashState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.cfg: dict[str, Any] = load_config()
        self.gh_version = 0
        self.nb_version = 0
        self.gh_ok = False
        self.gh_last_fetch = 0.0
        self.gh_data: dict[str, Any] = {}

        self.kg_last_fetch = 0.0
        self.kg_configured = False
        self.kg_summary = "Not connected | Add key in Setup"
        self.kg_items: list[dict[str, Any]] = []
        self.kg_prev_statuses: dict[str, str] = {}
        self.kg_boot_done = False

        self.kg_profile_version = 0
        self.kg_profile_ok = False
        self.kg_streak = 0
        self.kg_active_comps = 0
        self.kg_profile_data: dict[str, Any] = {}

        self.colab_last_ping = 0.0
        self.colab_live: dict[str, dict[str, Any]] = {}  # key -> entry
        self.colab_recent: dict[str, dict[str, Any]] = {}  # key -> finished/error entry kept 2h
        self.colab_prev_statuses: dict[str, str] = {}

        self.wake_event = threading.Event()
        self.force_gh = True
        self.force_kg = True
        self.poller_last_beat = 0.0
        self.poller_thread: threading.Thread | None = None

    def ensure_poller_running(self) -> None:
        with self.lock:
            if self.poller_thread is not None and self.poller_thread.is_alive():
                return
            t = threading.Thread(target=self.run_poller, daemon=True)
            self.poller_thread = t
            t.start()

    def reload_config(self) -> None:
        with self.lock:
            self.cfg = load_config()
            self.force_gh = True
            self.force_kg = True
        self.ensure_poller_running()
        HOTKEY.trigger_reload()
        self.wake_event.set()

    def request_refresh(self) -> None:
        with self.lock:
            self.force_gh = True
            self.force_kg = True
        self.ensure_poller_running()
        self.wake_event.set()

    def write_github_tsv(self, data: dict[str, Any]) -> None:
        with self.lock:
            self.gh_version += 1
            ver = self.gh_version
            self.gh_ok = bool(data.get("ok"))
            self.gh_data = data
            self.gh_last_fetch = time.time()

        hm = data.get("heatmap") or [0] * 126
        hm = (list(hm) + [0] * 126)[:126]
        updated = dt.datetime.now().strftime("%H:%M")

        lines = [
            f"version\t{ver}",
            f"user\t{sanitize(data.get('user', ''))}",
            f"repos\t{int(data.get('repos', 0) or 0)}",
            f"followers\t{int(data.get('followers', 0) or 0)}",
            f"total_year\t{int(data.get('total_year', 0) or 0)}",
            f"streak\t{int(data.get('streak', 0) or 0)}",
            f"today\t{sanitize(data.get('today', '0'))}",
            f"updated\t{updated}",
            f"status\t{sanitize(data.get('status', 'ok'))}",
            f"heatmap\t{','.join(str(max(0, min(4, int(v)))) for v in hm)}",
        ]
        acts = data.get("activities") or []
        for i in range(4):
            if i < len(acts):
                a = acts[i]
                lines.append(
                    f"act_{i + 1}\t{sanitize(a.get('badge'))}\t{sanitize(a.get('title'))}\t"
                    f"{sanitize(a.get('subtitle'))}\t{sanitize(a.get('rel'))}\t{sanitize(a.get('url'))}"
                )
            else:
                lines.append(f"act_{i + 1}\t\t\t\t\t")

        atomic_write_text(GITHUB_TSV, "\n".join(lines) + "\n")

    def write_kaggle_tsv(self, data: dict[str, Any]) -> None:
        with self.lock:
            self.kg_profile_version += 1
            ver = self.kg_profile_version
            self.kg_profile_ok = bool(data.get("ok"))
            self.kg_streak = int(data.get("streak", 0) or 0)
            self.kg_active_comps = int(data.get("active_comps", 0) or 0)
            self.kg_profile_data = data

        hm = data.get("heatmap") or [0] * 126
        hm = (list(hm) + [0] * 126)[:126]
        updated = dt.datetime.now().strftime("%H:%M")

        lines = [
            f"version\t{ver}",
            f"user\t{sanitize(data.get('user', ''))}",
            f"tier\t{sanitize(data.get('tier', ''))}",
            f"active_comps\t{int(data.get('active_comps', 0) or 0)}",
            f"total_comps\t{int(data.get('total_comps', 0) or 0)}",
            f"total_year\t{int(data.get('total_year', 0) or 0)}",
            f"streak\t{int(data.get('streak', 0) or 0)}",
            f"best_rank_pct\t{sanitize(data.get('best_rank_pct', '--'))}",
            f"best_rank_num\t{sanitize(data.get('best_rank_num', '--'))}",
            f"summary\t{sanitize(data.get('summary', ''))}",
            f"updated\t{updated}",
            f"status\t{sanitize(data.get('status', 'ok'))}",
            f"heatmap\t{','.join(str(max(0, min(4, int(v)))) for v in hm)}",
        ]
        comps = data.get("competitions") or []
        for i in range(4):
            if i < len(comps):
                c = comps[i]
                lines.append(
                    f"comp_{i + 1}\t{sanitize(c.get('rank_str'))}\t{sanitize(c.get('title'))}\t"
                    f"{sanitize(c.get('subtitle'))}\t{sanitize(c.get('delta_str'))}\t"
                    f"{sanitize(c.get('delta_dir'))}\t{sanitize(c.get('url'))}\t{sanitize(c.get('medal') or 'none')}"
                )
            else:
                lines.append(f"comp_{i + 1}\t\t\t\t\t\t\tnone")

        atomic_write_text(KAGGLE_TSV, "\n".join(lines) + "\n")

    def process_kaggle_result(self, res: dict[str, Any]) -> None:
        toasts: list[tuple[str, str]] = []
        with self.lock:
            self.kg_last_fetch = time.time()
            self.kg_configured = bool(res.get("configured"))
            self.kg_summary = sanitize(res.get("summary", ""))
            self.kg_items = list(res.get("items") or [])
            notify = bool(self.cfg.get("notify_kaggle", True))

            for item in self.kg_items:
                item_id = item["id"]
                new_st = item["status"]
                old_st = self.kg_prev_statuses.get(item_id)
                if self.kg_boot_done and notify and old_st in ("running", "queued") and new_st in ("finished", "error"):
                    label = "finished" if new_st == "finished" else "errored"
                    toasts.append((f"Kaggle notebook {label}", item.get("raw_title") or item["title"]))
                self.kg_prev_statuses[item_id] = new_st
            self.kg_boot_done = True

        for t, b in toasts:
            send_toast(t, b)
        self.write_notebooks_tsv()

    def handle_colab_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        toasts: list[tuple[str, str]] = []
        if payload.get("clearTest"):
            with self.lock:
                self.colab_live = {k: v for k, v in self.colab_live.items() if not k.startswith("test:")}
                self.colab_recent = {k: v for k, v in self.colab_recent.items() if not k.startswith("test:")}
                self.colab_prev_statuses = {k: v for k, v in self.colab_prev_statuses.items() if not k.startswith("test:")}
            self.write_notebooks_tsv()
            return {"ok": True, "cleared": True}

        tabs = payload.get("tabs")
        if not isinstance(tabs, list):
            tabs = []

        with self.lock:
            self.colab_last_ping = now
            notify = bool(self.cfg.get("notify_colab", True))
            incoming_keys: set[str] = set()

            for raw in tabs:
                if not isinstance(raw, dict):
                    continue
                tab_id = raw.get("tabId")
                url = sanitize(raw.get("url") or "https://colab.research.google.com/")
                key = str(raw.get("key") or (f"tab:{tab_id}" if tab_id is not None else f"url:{url}"))
                incoming_keys.add(key)

                raw_title = sanitize(raw.get("title") or "Colab Notebook")
                raw_title = re.sub(r"\s*-\s*(Google\s+)?Colab\s*$", "", raw_title, flags=re.I) or "Colab Notebook"
                status = str(raw.get("status") or "idle").lower()
                if status not in STATUS_PRIORITY:
                    status = "idle"
                runtime = sanitize(raw.get("runtime") or "")
                running_cells = int(raw.get("runningCells") or 0)
                queued_cells = int(raw.get("queuedCells") or 0)
                duration_sec = raw.get("durationSec")
                finished_at = float(raw.get("finishedAt") or 0)
                if finished_at > 1e12:
                    finished_at /= 1000.0
                started_at = float(raw.get("startedAt") or 0)
                if started_at > 1e12:
                    started_at /= 1000.0
                sort_ts = float(raw.get("updatedAt") or now)
                if sort_ts > 1e12:
                    sort_ts /= 1000.0

                sub_parts: list[str] = []
                if runtime:
                    sub_parts.append(runtime)
                if status == "running":
                    if running_cells > 0:
                        sub_parts.append(f"{running_cells} cell{'s' if running_cells != 1 else ''}")
                    if queued_cells > 0:
                        sub_parts.append(f"+{queued_cells} queued")
                    if started_at > 0 and now >= started_at:
                        dur = format_duration(now - started_at)
                        if dur:
                            sub_parts.append(dur)
                elif status in ("finished", "error"):
                    if duration_sec:
                        dur = format_duration(duration_sec)
                        if dur:
                            sub_parts.append(f"took {dur}")
                    if finished_at > 0:
                        sub_parts.append(relative_time(finished_at))
                elif status == "queued":
                    if queued_cells > 0:
                        sub_parts.append(f"{queued_cells} queued")
                else:
                    if not sub_parts:
                        sub_parts.append("open in Chrome")

                entry = {
                    "id": key,
                    "platform": "COLAB",
                    "status": status,
                    "title": truncate(raw_title, 29),
                    "subtitle": truncate(" | ".join(sub_parts) or "Colab notebook", 36),
                    "badge_text": BADGE_MAP.get(status, "IDLE"),
                    "url": url,
                    "sort_ts": sort_ts,
                    "last_seen": now,
                    "raw_title": raw_title,
                }

                prev_st = self.colab_prev_statuses.get(key)
                if notify and prev_st in ("running", "queued") and status in ("finished", "error"):
                    label = "finished" if status == "finished" else "errored"
                    dur_txt = format_duration(duration_sec)
                    body = f"{raw_title}" + (f" ({dur_txt})" if dur_txt else "")
                    toasts.append((f"Colab notebook {label}", body))
                self.colab_prev_statuses[key] = status

                self.colab_live[key] = entry
                if status in ("finished", "error"):
                    self.colab_recent[key] = dict(entry)
                elif status in ("running", "queued") and key in self.colab_recent:
                    del self.colab_recent[key]

            # Remove closed tabs from live map (keep recent finished/error for 2h)
            if not payload.get("partial"):
                for k in list(self.colab_live.keys()):
                    if k not in incoming_keys and not k.startswith("sim:"):
                        del self.colab_live[k]

        for t, b in toasts:
            send_toast(t, b)
        self.write_notebooks_tsv()
        return {"ok": True, "tabs": len(self.colab_live)}

    def start_colab_simulation(self) -> dict[str, Any]:
        sim_key = "sim:demo_train"
        now = time.time()

        def run_sim() -> None:
            self.handle_colab_sync(
                {
                    "partial": True,
                    "tabs": [
                        {
                            "key": sim_key,
                            "title": "Demo Training Run (CabinDash)",
                            "status": "running",
                            "runtime": "T4 GPU",
                            "runningCells": 1,
                            "queuedCells": 2,
                            "startedAt": now,
                            "updatedAt": now,
                            "url": "https://colab.research.google.com/",
                        }
                    ],
                }
            )
            time.sleep(6.0)
            end = time.time()
            self.handle_colab_sync(
                {
                    "partial": True,
                    "tabs": [
                        {
                            "key": sim_key,
                            "title": "Demo Training Run (CabinDash)",
                            "status": "finished",
                            "runtime": "T4 GPU",
                            "durationSec": end - now,
                            "finishedAt": end,
                            "updatedAt": end,
                            "url": "https://colab.research.google.com/",
                        }
                    ],
                }
            )

        threading.Thread(target=run_sim, daemon=True).start()
        return {"ok": True, "message": "Simulated 6s Colab run started"}

    def write_notebooks_tsv(self) -> None:
        now = time.time()
        with self.lock:
            # Prune stale live Colab tabs (>90s without heartbeat) and old recent (>2h)
            for k in list(self.colab_live.keys()):
                if now - self.colab_live[k].get("last_seen", 0) > 90:
                    del self.colab_live[k]
            for k in list(self.colab_recent.keys()):
                if now - self.colab_recent[k].get("sort_ts", 0) > 7200:
                    del self.colab_recent[k]

            colab_connected = 1 if (self.colab_last_ping > 0 and (now - self.colab_last_ping) <= 35) else 0
            colab_tab_count = len([k for k in self.colab_live if not k.startswith("sim:")])

            combined_map: dict[str, dict[str, Any]] = {}
            for item in self.kg_items:
                combined_map[item["id"]] = item
            for k, entry in self.colab_recent.items():
                combined_map[k] = entry
            for k, entry in self.colab_live.items():
                combined_map[k] = entry

            items = list(combined_map.values())
            items.sort(
                key=lambda x: (
                    STATUS_PRIORITY.get(x.get("status", "idle"), 4),
                    -float(x.get("sort_ts", 0.0)),
                )
            )
            items = items[:12]
            running_count = sum(1 for x in items if x.get("status") == "running")

            self.nb_version += 1
            ver = self.nb_version
            kg_conf = 1 if self.kg_configured else 0
            kg_sum = sanitize(self.kg_summary or ("Not connected" if not kg_conf else "0 notebooks"))

        updated = dt.datetime.now().strftime("%H:%M")
        lines = [
            f"version\t{ver}",
            f"running_count\t{running_count}",
            f"kaggle_configured\t{kg_conf}",
            f"kaggle_summary\t{kg_sum}",
            f"colab_connected\t{colab_connected}",
            f"colab_tab_count\t{colab_tab_count}",
            f"updated\t{updated}",
        ]
        for x in items:
            lines.append(
                "\t".join(
                    [
                        "item",
                        sanitize(x.get("platform", "")),
                        sanitize(x.get("status", "idle")),
                        sanitize(x.get("title", "")),
                        sanitize(x.get("subtitle", "")),
                        sanitize(x.get("badge_text", "")),
                        sanitize(x.get("url", "")),
                        f"{float(x.get('sort_ts', 0.0)):.0f}",
                    ]
                )
            )

        atomic_write_text(NOTEBOOKS_TSV, "\n".join(lines) + "\n")

    def health_payload(self) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            return {
                "ok": True,
                "service": "CabinDash",
                "github_ok": self.gh_ok,
                "github_user": self.cfg.get("github_username", ""),
                "github_last_fetch": int(self.gh_last_fetch),
                "kaggle_configured": self.kg_configured,
                "kaggle_summary": self.kg_summary,
                "kaggle_profile_ok": self.kg_profile_ok,
                "kaggle_streak": self.kg_streak,
                "kaggle_active_comps": self.kg_active_comps,
                "kg_profile_version": self.kg_profile_version,
                "colab_connected": bool(self.colab_last_ping > 0 and (now - self.colab_last_ping) <= 35),
                "colab_tabs": len(self.colab_live),
                "colab_last_ping": int(self.colab_last_ping),
                "hotkey": HOTKEY.hotkey_str,
                "hotkey_active": HOTKEY.hotkey_active,
                "poller_alive": bool(self.poller_thread is not None and self.poller_thread.is_alive()),
                "poller_heartbeat_age_sec": round(now - self.poller_last_beat, 1) if self.poller_last_beat > 0 else -1,
                "gh_version": self.gh_version,
                "nb_version": self.nb_version,
            }

    def run_poller(self) -> None:
        log("Poller thread started")
        try:
            self.write_notebooks_tsv()
        except Exception as exc:
            log(f"Initial notebooks TSV write error: {exc}")
        last_nb_heartbeat = 0.0
        gh_retry_at = 0.0
        kg_retry_at = 0.0

        while True:
            try:
                now = time.time()
                with self.lock:
                    self.poller_last_beat = now
                    if now < self.gh_last_fetch:
                        self.gh_last_fetch = 0.0
                    if now < self.kg_last_fetch:
                        self.kg_last_fetch = 0.0
                    cfg = dict(self.cfg)
                    gh_interval = max(30, int(cfg.get("refresh_github_sec", 180)))
                    kg_interval = max(20, int(cfg.get("refresh_kaggle_sec", 45)))
                    do_gh = self.force_gh or (now >= gh_retry_at and (now - self.gh_last_fetch >= gh_interval))
                    do_kg = self.force_kg or (now >= kg_retry_at and (now - self.kg_last_fetch >= kg_interval))
                    self.force_gh = False
                    self.force_kg = False

                if do_gh:
                    try:
                        gh = fetch_github_data(cfg.get("github_username", ""), cfg.get("github_token", ""))
                        self.write_github_tsv(gh)
                        gh_retry_at = 0.0
                        log(
                            f"GitHub synced: user={gh.get('user')} total={gh.get('total_year')} "
                            f"streak={gh.get('streak')} acts={len(gh.get('activities', []))}"
                        )
                    except Exception as exc:
                        log(f"GitHub fetch error (retrying in 10s): {exc}")
                        with self.lock:
                            self.gh_ok = False
                        gh_retry_at = time.time() + 10.0
                        if not GITHUB_TSV.exists():
                            try:
                                self.write_github_tsv(
                                    {
                                        "ok": False,
                                        "user": cfg.get("github_username", ""),
                                        "status": truncate(str(exc), 40),
                                        "heatmap": [0] * 126,
                                        "activities": [],
                                    }
                                )
                            except Exception as wexc:
                                log(f"GitHub error TSV write failed: {wexc}")

                if do_kg:
                    kg_user, kg_key = resolve_kaggle_creds(cfg)
                    try:
                        kg = fetch_kaggle_data(kg_user, kg_key)
                        self.process_kaggle_result(kg)
                        kg_retry_at = 0.0
                        log(f"Kaggle synced: configured={kg.get('configured')} items={len(kg.get('items', []))}")
                    except Exception as exc:
                        log(f"Kaggle fetch error (retrying in 10s): {exc}")
                        kg_retry_at = time.time() + 10.0
                        try:
                            self.write_notebooks_tsv()
                        except Exception as wexc:
                            log(f"Notebooks TSV write failed: {wexc}")

                    try:
                        kp = fetch_kaggle_profile_and_ranks(kg_user)
                        self.write_kaggle_tsv(kp)
                        log(
                            f"Kaggle profile synced: user={kp.get('user')} total={kp.get('total_year')} "
                            f"streak={kp.get('streak')} comps={len(kp.get('competitions', []))}"
                        )
                    except Exception as exc:
                        log(f"Kaggle profile error (retrying in 10s): {exc}")
                        kg_retry_at = time.time() + 10.0
                        if not KAGGLE_TSV.exists():
                            try:
                                self.write_kaggle_tsv(
                                    {
                                        "ok": False,
                                        "user": kg_user,
                                        "status": truncate(str(exc), 40),
                                        "heatmap": [0] * 126,
                                        "competitions": [],
                                    }
                                )
                            except Exception as wexc:
                                log(f"Kaggle error TSV write failed: {wexc}")

                # Periodically refresh notebooks TSV to expire stale Colab connection indicator
                if time.time() - last_nb_heartbeat >= 15:
                    self.write_notebooks_tsv()
                    last_nb_heartbeat = time.time()

                with self.lock:
                    self.poller_last_beat = time.time()
                self.wake_event.wait(timeout=5.0)
                self.wake_event.clear()
            except Exception as exc:
                log(f"Poller loop unexpected error: {exc}\n{traceback.format_exc()}")
                time.sleep(5.0)


STATE = CabinDashState()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return  # suppress stderr console spam

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            body = self.rfile.read(min(length, 1_048_576))
            data = json.loads(body.decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/health":
            self._send_json(200, STATE.health_payload())
        elif path == "/api/state":
            self._send_json(
                200,
                {
                    "ok": True,
                    "health": STATE.health_payload(),
                    "github": STATE.gh_data,
                    "colab_tabs": list(STATE.colab_live.values()),
                },
            )
        else:
            self._send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        body = self._read_json()

        if path == "/api/colab/sync":
            res = STATE.handle_colab_sync(body)
            self._send_json(200, res)
        elif path == "/api/colab/simulate":
            res = STATE.start_colab_simulation()
            self._send_json(200, res)
        elif path == "/api/refresh":
            STATE.request_refresh()
            self._send_json(200, {"ok": True})
        elif path == "/api/reload":
            STATE.reload_config()
            self._send_json(200, {"ok": True})
        elif path == "/api/toggle-visibility":
            ok = toggle_rainmeter_visibility()
            self._send_json(200, {"ok": ok})
        elif path == "/api/sync-mond":
            try:
                res = update_mond_accent()
                self._send_json(200, res)
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})
        elif path == "/api/test-github":
            user = sanitize(body.get("username", ""))
            tok = sanitize(body.get("token", ""))
            try:
                gh = fetch_github_data(user, tok)
                self._send_json(
                    200,
                    {
                        "ok": gh.get("ok", False),
                        "user": gh.get("user"),
                        "repos": gh.get("repos"),
                        "total_year": gh.get("total_year"),
                        "streak": gh.get("streak"),
                    },
                )
            except Exception as exc:
                self._send_json(200, {"ok": False, "error": str(exc)})
        elif path == "/api/test-kaggle":
            user = sanitize(body.get("username", ""))
            key = sanitize(body.get("key", ""))
            if not key:
                user, key = resolve_kaggle_creds(load_config())
            if not key:
                self._send_json(200, {"ok": False, "error": "No Kaggle key provided"})
                return
            try:
                res = fetch_kaggle_data(user, key)
                if res.get("error"):
                    self._send_json(200, {"ok": False, "error": res["error"]})
                else:
                    self._send_json(200, {"ok": True, "summary": res.get("summary", ""), "count": len(res.get("items", []))})
            except Exception as exc:
                self._send_json(200, {"ok": False, "error": str(exc)})
        else:
            self._send_json(404, {"ok": False, "error": "Not found"})


class SingleInstanceServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def main() -> int:
    socket.setdefaulttimeout(15)
    cfg = load_config()
    port = int(cfg.get("port", 47831))
    try:
        server = SingleInstanceServer(("127.0.0.1", port), Handler)
    except OSError:
        # Already running
        return 0

    log(f"CabinDash service starting on 127.0.0.1:{port} (pid={os.getpid()})")
    HOTKEY.start()
    STATE.ensure_poller_running()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        log("CabinDash service stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
