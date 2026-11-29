"""读写 _apps / _legal（条款正文用 Markdown）。"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
APPS_DIR = ROOT / "_apps"
LEGAL_DIR = ROOT / "_legal"
INCLUDES_DIR = ROOT / "_includes"
SCREENSHOTS_DIR = ROOT / "assets" / "screenshots"
VIDEOS_DIR = ROOT / "assets" / "videos"

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
INCLUDE_RE = re.compile(r"\{%\s*include\s+([^\s%]+)\s*%\}")


def list_apps() -> list[dict[str, Any]]:
    apps: list[dict[str, Any]] = []
    if not APPS_DIR.exists():
        return apps
    for path in sorted(APPS_DIR.glob("*.md")):
        data, _ = read_front_matter(path)
        slug = path.stem
        apps.append(
            {
                "slug": slug,
                "app_name": data.get("app_name") or data.get("title") or slug,
                "ios_app_id": data.get("ios_app_id", ""),
                "app_description": data.get("app_description", ""),
                "app_description_zh": data.get("app_description_zh", ""),
                "device_color": data.get("device_color", "black"),
                "has_privacy_custom": _has_custom_legal(slug, "privacy"),
                "has_terms_custom": _has_custom_legal(slug, "terms"),
            }
        )
    return apps


def get_app(slug: str) -> dict[str, Any] | None:
    path = APPS_DIR / f"{slug}.md"
    if not path.exists():
        return None
    data, body = read_front_matter(path)
    features = data.get("features") or []
    return {
        "slug": slug,
        "app_name": data.get("app_name") or data.get("title") or slug,
        "ios_app_id": str(data.get("ios_app_id") or ""),
        "ios_app_country": data.get("ios_app_country", "us"),
        "app_description": data.get("app_description", ""),
        "app_description_zh": data.get("app_description_zh", ""),
        "device_color": data.get("device_color", "black"),
        "features": features,
        "body": body.strip(),
        "whats_new": data.get("whats_new"),
    }


def save_app(
    slug: str,
    *,
    app_name: str,
    ios_app_id: str,
    app_description: str,
    app_description_zh: str,
    device_color: str,
    ios_app_country: str = "us",
    features: list[dict[str, str]] | None = None,
    create_legal: bool = True,
) -> None:
    if not SLUG_RE.match(slug):
        raise ValueError("slug 仅允许小写字母、数字与连字符，如 my-cool-app")
    APPS_DIR.mkdir(parents=True, exist_ok=True)
    existing = get_app(slug)
    fm: dict[str, Any] = {
        "title": app_name,
        "layout": "app",
        "app_name": app_name,
        "ios_app_id": int(ios_app_id) if str(ios_app_id).isdigit() else ios_app_id,
        "ios_app_country": ios_app_country or "us",
        "app_description": app_description,
        "app_description_zh": app_description_zh,
        "device_color": device_color or "black",
    }
    clean_features = [f for f in (features or []) if f.get("title")]
    if clean_features:
        fm["features"] = clean_features
    if existing and existing.get("whats_new"):
        fm["whats_new"] = existing["whats_new"]

    body = (existing or {}).get("body") or ""
    write_front_matter(APPS_DIR / f"{slug}.md", fm, body)

    if create_legal:
        ensure_legal_stubs(slug, app_name)


def delete_app(slug: str) -> list[str]:
    """删除 App 及相关法律页 / include / 本地媒体。返回已删路径列表。"""
    if not SLUG_RE.match(slug):
        raise ValueError("slug 无效")
    removed: list[str] = []

    app_path = APPS_DIR / f"{slug}.md"
    if app_path.exists():
        app_path.unlink()
        removed.append(str(app_path.relative_to(ROOT)))

    legal_dir = LEGAL_DIR / slug
    if legal_dir.exists():
        shutil.rmtree(legal_dir)
        removed.append(str(legal_dir.relative_to(ROOT)) + "/")

    for doc_type in ("privacy", "terms"):
        include_path = INCLUDES_DIR / f"legal-{slug}-{doc_type}.html"
        if include_path.exists():
            include_path.unlink()
            removed.append(str(include_path.relative_to(ROOT)))

    for base in (SCREENSHOTS_DIR, VIDEOS_DIR):
        media = base / slug
        if media.exists():
            shutil.rmtree(media)
            removed.append(str(media.relative_to(ROOT)) + "/")

    if not removed:
        raise ValueError(f"未找到 App：{slug}")
    return removed


def ensure_legal_stubs(slug: str, app_name: str) -> None:
    legal_app = LEGAL_DIR / slug
    legal_app.mkdir(parents=True, exist_ok=True)
    for doc_type, title, title_zh in (
        ("privacy", "Privacy Policy", "隐私政策"),
        ("terms", "Terms of Use", "使用条款"),
    ):
        path = legal_app / f"{doc_type}.md"
        if path.exists():
            data, body = read_front_matter(path)
            data["app_name"] = app_name
            data["app_slug"] = slug
            write_front_matter(path, data, body)
            continue
        fm = {
            "layout": "legal",
            "title": title,
            "title_zh": title_zh,
            "app_slug": slug,
            "app_name": app_name,
            "doc_type": doc_type,
        }
        write_front_matter(path, fm, "")


def get_legal(slug: str, doc_type: str) -> dict[str, str]:
    legal_md = LEGAL_DIR / slug / f"{doc_type}.md"
    include_path = INCLUDES_DIR / f"legal-{slug}-{doc_type}.html"
    en, zh = "", ""
    source = "empty"

    if legal_md.exists():
        _, body = read_front_matter(legal_md)
        body_stripped = body.strip()
        if body_stripped and "legalPanel" in body_stripped and "markdown=" in body_stripped:
            en, zh = parse_legal_panels(body_stripped)
            source = "markdown"
        elif body_stripped and INCLUDE_RE.search(body_stripped):
            m = INCLUDE_RE.search(body_stripped)
            assert m
            inc = INCLUDES_DIR / m.group(1).strip()
            if inc.exists():
                en, zh = parse_legal_panels(inc.read_text(encoding="utf-8"))
                source = "include"
        elif body_stripped and "legalPanel" in body_stripped:
            en, zh = parse_legal_panels(body_stripped)
            source = "html"
        elif include_path.exists():
            en, zh = parse_legal_panels(include_path.read_text(encoding="utf-8"))
            source = "include"
    elif include_path.exists():
        en, zh = parse_legal_panels(include_path.read_text(encoding="utf-8"))
        source = "include"

    app = get_app(slug)
    return {
        "slug": slug,
        "doc_type": doc_type,
        "app_name": (app or {}).get("app_name", slug),
        "en": en,
        "zh": zh,
        "has_custom": bool(en.strip() or zh.strip()),
        "source": source,
    }


def save_legal(slug: str, doc_type: str, en: str, zh: str, app_name: str) -> None:
    """把中英 Markdown 写入 _legal/<slug>/<doc>.md（Jekyll markdown=\"1\"）。"""
    if doc_type not in ("privacy", "terms"):
        raise ValueError("doc_type 必须是 privacy 或 terms")
    ensure_legal_stubs(slug, app_name)
    include_name = f"legal-{slug}-{doc_type}.html"
    include_path = INCLUDES_DIR / include_name
    legal_md = LEGAL_DIR / slug / f"{doc_type}.md"

    en = en.strip()
    zh = zh.strip()
    data, _ = read_front_matter(legal_md)
    data["app_name"] = app_name
    data["app_slug"] = slug

    if not en and not zh:
        if include_path.exists():
            include_path.unlink()
        write_front_matter(legal_md, data, "")
        return

    body = build_legal_markdown_body(en, zh)
    write_front_matter(legal_md, data, body)
    # 新流程不再用独立 HTML include
    if include_path.exists():
        include_path.unlink()


def parse_legal_panels(html: str) -> tuple[str, str]:
    return _extract_panel(html, "en"), _extract_panel(html, "zh")


def _extract_panel(html: str, lang: str) -> str:
    pattern = re.compile(
        rf'<div\s+class="legalPanel"\s+data-lang="{lang}"[^>]*>(.*?)</div>\s*(?=<div\s+class="legalPanel"|$)',
        re.DOTALL | re.IGNORECASE,
    )
    m = pattern.search(html)
    if not m:
        return ""
    return m.group(1).strip()


def build_legal_markdown_body(en_md: str, zh_md: str) -> str:
    en_block = en_md or "_Empty._"
    zh_block = zh_md or "_空_"
    return (
        '<div class="legalPanel" data-lang="en" markdown="1">\n\n'
        f"{en_block}\n\n"
        "</div>\n\n"
        '<div class="legalPanel" data-lang="zh" hidden markdown="1">\n\n'
        f"{zh_block}\n\n"
        "</div>\n"
    )


def _has_custom_legal(slug: str, doc_type: str) -> bool:
    legal = get_legal(slug, doc_type)
    return bool(legal.get("has_custom"))


def read_front_matter(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    data = yaml.safe_load(parts[1]) or {}
    body = parts[2]
    if body.startswith("\n"):
        body = body[1:]
    return data, body


def write_front_matter(path: Path, data: dict[str, Any], body: str) -> None:
    dumped = yaml.safe_dump(
        data,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
    ).strip()
    body = body or ""
    if body and not body.endswith("\n"):
        body += "\n"
    content = f"---\n{dumped}\n---\n"
    if body:
        content += f"\n{body}" if not body.startswith("\n") else body
        if not content.endswith("\n"):
            content += "\n"
    else:
        content += "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
