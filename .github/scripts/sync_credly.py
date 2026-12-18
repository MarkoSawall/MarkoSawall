#!/usr/bin/env python3
"""Synchronize the profile's public Credly credentials and generated gallery."""

import argparse
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse

USERNAME = "marko-sawall"
PROFILE = f"https://www.credly.com/users/{USERNAME}"
ROOT = Path(__file__).resolve().parents[2]
ASSETS = Path("assets/credly")
START = "## Certifications & credentials\n"
END = "\n## What drives me"
USER_AGENT = "MarkoSawall-profile-credly-sync"


def fetch(url, accept):
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read(20_000_001)
                if len(body) > 20_000_000:
                    raise ValueError(f"Response exceeds size limit: {url}")
                return body
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 2:
                raise RuntimeError(f"Failed to retrieve {url} after 3 attempts: {exc}") from exc
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def fetch_badges():
    badges = []
    total = pages = None
    page = 1
    while pages is None or page <= pages:
        query = urlencode({"page": page, "per": 48, "sort": "most_popular", "filter": "all"})
        payload = json.loads(fetch(f"{PROFILE}/badges.json?{query}", "application/json"))
        data, meta = payload["data"], payload["metadata"]
        if not isinstance(data, list) or not isinstance(meta, dict):
            raise ValueError("Invalid Credly data or pagination metadata")
        if page == 1:
            total, pages = meta["total_count"], meta["total_pages"]
            if type(total) is not int or type(pages) is not int or total < 1 or not 1 <= pages <= 100:
                raise ValueError("Credly reported an empty or invalid badge collection")
        if (meta["current_page"] != page or meta["total_count"] != total
                or meta["total_pages"] != pages or meta["count"] != len(data) or not data):
            raise ValueError(f"Inconsistent Credly pagination on page {page}")
        badges.extend(data)
        page += 1
    if len(badges) != total:
        raise ValueError(f"Incomplete Credly response: got {len(badges)} of {total} badges")
    return badges


def normalize(raw):
    badge_id = str(uuid.UUID(raw["id"]))
    template = raw["badge_template"]
    name = template["name"]
    issue = date.fromisoformat(raw["issued_at_date"]).isoformat()
    expiry = raw["expires_at_date"]
    if expiry is not None:
        expiry = date.fromisoformat(expiry).isoformat()
    entities = raw["issuer"]["entities"]
    issuer = next((e["entity"]["name"] for e in entities if e.get("primary")), None)
    if not issuer and len(entities) == 1:
        issuer = entities[0]["entity"]["name"]
    skills = template["skills"]
    image = raw.get("image_url") or template["image_url"]
    parsed = urlparse(image)
    if (not isinstance(name, str) or not name.strip() or not isinstance(issuer, str)
            or not issuer.strip() or not isinstance(skills, list)
            or any(not isinstance(s.get("name"), str) or not s["name"].strip() for s in skills)
            or parsed.scheme != "https" or parsed.hostname != "images.credly.com"
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise ValueError(f"Invalid or incomplete credential metadata for {badge_id}")
    return {
        "id": badge_id,
        "name": name,
        "image_url": image,
        "verification_url": f"https://www.credly.com/badges/{badge_id}",
        "issued_at": issue,
        "expires_at": expiry,
        "issuer": issuer,
        "skills": sorted({s["name"] for s in skills}, key=str.casefold),
    }


def image_extension(content):
    if len(content) < 100:
        raise ValueError("Credly returned an empty or truncated badge image")
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        if content[12:16] != b"IHDR" or int.from_bytes(content[16:20], "big") < 32 or int.from_bytes(content[20:24], "big") < 32:
            raise ValueError("Credly returned an invalid or placeholder PNG")
        return "png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "webp"
    raise ValueError("Credly returned an unsupported or invalid badge image")


def stats(badges, today):
    return {
        "total": len(badges),
        "active": sum(not b["expires_at"] or date.fromisoformat(b["expires_at"]) >= today for b in badges),
        "issuers": len({b["issuer"].casefold() for b in badges}),
        "skills": len({s.casefold() for b in badges for s in b["skills"]}),
    }


def summary_svg(counts, dark):
    title, text, border, icon = (
        ("#58a6ff", "#c9d1d9", "#30363d", "#1f6feb") if dark else
        ("#0969da", "#1f2328", "#d0d7de", "#0969da")
    )
    labels = [("Total Badges", counts["total"]), ("Unique Issuers", counts["issuers"]),
              ("Unique Skills", counts["skills"]), ("Active Badges", counts["active"])]
    rows = []
    for i, (label, value) in enumerate(labels):
        y = 81 + i * 24
        rows.append(f'<circle cx="32" cy="{y-5}" r="5" fill="none" stroke="{icon}" stroke-width="2"/>'
                    f'<text x="50" y="{y}" class="label">{label}:</text>'
                    f'<text x="275" y="{y}" class="value" text-anchor="end">{value}</text>')
    desc = f'{counts["total"]} total badges, {counts["active"]} active, {counts["issuers"]} issuers, {counts["skills"]} skills'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="186" viewBox="0 0 300 186" role="img">'
            f'<title>Credentials</title><desc>{html.escape(desc)}</desc>'
            f'<style>text{{font-family:Segoe UI,Ubuntu,sans-serif}}'
            f'.heading{{font-size:18px;font-weight:600;fill:{title}}}'
            f'.label{{font-size:14px;fill:{text}}}.value{{font-size:14px;font-weight:600;fill:{title}}}</style>'
            f'<rect x=".5" y=".5" width="299" height="185" rx="12" fill="none" stroke="{border}"/>'
            f'<circle cx="33" cy="27" r="6" fill="none" stroke="{icon}" stroke-width="2"/>'
            f'<text x="50" y="33" class="heading">Credentials</text>{"".join(rows)}</svg>\n').encode()


def named_asset(prefix, extension, content):
    return ASSETS / f"{prefix}-{hashlib.sha256(content).hexdigest()[:16]}.{extension}"


def render_section(badges, dark_path, light_path):
    lines = [
        START.rstrip(),
        "",
        "Credentials from my public [Credly profile](https://www.credly.com/users/marko-sawall), updated automatically and shown newest first. Expired credentials remain listed; the **Active** count includes only those that have not expired.",
        "",
        "<!-- Generated by .github/scripts/sync_credly.py; see .github/CREDLY_SYNC.md. -->",
        '<p align="center">',
        "  <picture>",
        f'    <source media="(prefers-color-scheme: dark)" srcset="./{dark_path.as_posix()}">',
        f'    <img src="./{light_path.as_posix()}" width="300" alt="Credly summary: total badges, unique issuers, unique skills and active badges.">',
        "  </picture>",
        "</p>",
        "",
        '<p align="center">',
    ]
    for badge in badges:
        name = html.escape(badge["name"], quote=True)
        lines.append(f'  <a href="{badge["verification_url"]}"><img src="./{badge["local_image"]}" width="118" alt="{name}"></a>')
    lines.extend(["  <br>", f'  <a href="{PROFILE}"><b>View all credentials on Credly →</b></a>', "</p>", ""])
    return "\n".join(lines)


def synchronize(root, today, expected_total=None, expected_active=None):
    badges = [normalize(b) for b in fetch_badges()]
    ids = {b["id"] for b in badges}
    if len(ids) != len(badges):
        raise ValueError("Credly returned duplicate badges")
    previous_path = root / ASSETS / "badges.json"
    if previous_path.exists():
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        missing = {b["id"] for b in previous["badges"]} - ids
        if missing:
            raise ValueError(f"Previously synchronized badges are missing from Credly: {', '.join(sorted(missing))}")
    badges.sort(key=lambda b: b["id"])
    badges.sort(key=lambda b: b["issued_at"], reverse=True)
    counts = stats(badges, today)
    if expected_total is not None and counts["total"] != expected_total:
        raise ValueError(f"Expected {expected_total} badges, received {counts['total']}")
    if expected_active is not None and counts["active"] != expected_active:
        raise ValueError(f"Expected {expected_active} active badges, received {counts['active']}")

    files = {}
    for badge in badges:
        content = fetch(badge["image_url"], "image/*")
        path = named_asset(badge["id"], image_extension(content), content)
        files[path] = content
        badge["local_image"] = path.as_posix()
    dark = summary_svg(counts, True)
    light = summary_svg(counts, False)
    dark_path = named_asset("summary-dark", "svg", dark)
    light_path = named_asset("summary-light", "svg", light)
    files[dark_path], files[light_path] = dark, light
    files[ASSETS / "badges.json"] = (json.dumps({"badges": badges}, ensure_ascii=False, indent=2) + "\n").encode()
    readme_path = root / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise ValueError("README credential section boundaries are missing or ambiguous")
    start = readme.index(START)
    end = readme.index(END, start)
    new_readme = readme[:start] + render_section(badges, dark_path, light_path) + readme[end:]

    # All network requests and validation finish before the existing snapshot is changed.
    for path, content in files.items():
        destination = root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists() or destination.read_bytes() != content:
            destination.write_bytes(content)
    readme_path.write_text(new_readme, encoding="utf-8")
    for path in (root / ASSETS).iterdir():
        if path.is_file() and path.relative_to(root) not in files and re.fullmatch(
                r"(?:[0-9a-f-]{36}|summary-(?:dark|light))-[0-9a-f]{16}\.(?:png|jpg|webp|svg)", path.name):
            path.unlink()
    print(f"Credly snapshot: {counts['total']} total, {counts['active']} active, "
          f"{counts['issuers']} issuers, {counts['skills']} skills")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--expect-total", type=int)
    parser.add_argument("--expect-active", type=int)
    args = parser.parse_args()
    try:
        synchronize(ROOT, datetime.now(timezone.utc).date(), args.expect_total, args.expect_active)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        print(f"Credly synchronization failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
