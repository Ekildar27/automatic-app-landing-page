"""读写 _apps / _legal（条款正文用 Markdown，保存时转成 HTML 保证表格等正确展示）。"""
from __future__ import annotations

import base64
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

try:
    import markdown as md_lib
except ImportError:  # pragma: no cover
    md_lib = None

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
        if body_stripped and "legalPanel" in body_stripped:
            en, zh = parse_legal_panels(body_stripped)
            if "EKILDAR_MD_B64:" in body_stripped:
                source = "markdown-html"
            elif MD_START in body_stripped:
                source = "markdown-html-legacy"
            elif "markdown=" in body_stripped:
                source = "markdown"
            else:
                source = "html"
        elif body_stripped and INCLUDE_RE.search(body_stripped):
            m = INCLUDE_RE.search(body_stripped)
            assert m
            inc = INCLUDES_DIR / m.group(1).strip()
            if inc.exists():
                en, zh = parse_legal_panels(inc.read_text(encoding="utf-8"))
                source = "include"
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


# 旧格式（会被 Markdown 里的 --- 提前截断 HTML 注释，导致原文露出来）
MD_START = "<!--EKILDAR_MD_START-->"
MD_END = "<!--EKILDAR_MD_END-->"
# 新格式：单行 base64 注释，页面上只渲染 HTML
MD_B64_RE = re.compile(r"<!--EKILDAR_MD_B64:([A-Za-z0-9+/=]+)-->")


def save_legal(slug: str, doc_type: str, en: str, zh: str, app_name: str) -> None:
    """粘贴 Markdown → 转 HTML 写入法律页（表格/引用/加粗可靠展示）。"""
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

    body = build_legal_html_body(en, zh)
    write_front_matter(legal_md, data, body)
    if include_path.exists():
        include_path.unlink()


def parse_legal_panels(html: str) -> tuple[str, str]:
    return _extract_panel_source(html, "en"), _extract_panel_source(html, "zh")


def _extract_panel_source(html: str, lang: str) -> str:
    """优先取出保存的 Markdown 原文，便于再次编辑。"""
    pattern = re.compile(
        rf'<div\s+class="legalPanel"\s+data-lang="{lang}"[^>]*>(.*?)</div>\s*(?=<div\s+class="legalPanel"|$)',
        re.DOTALL | re.IGNORECASE,
    )
    m = pattern.search(html)
    if not m:
        return ""
    inner = m.group(1).strip()
    md = _extract_stored_markdown(inner)
    if md is not None:
        return md
    # 旧版 markdown="1" 面板：正文即 Markdown
    if 'markdown="1"' in m.group(0) or "markdown='1'" in m.group(0):
        return inner
    return ""


def _extract_stored_markdown(inner: str) -> str | None:
    m = MD_B64_RE.search(inner)
    if m:
        try:
            return base64.b64decode(m.group(1).encode("ascii")).decode("utf-8")
        except Exception:  # noqa: BLE001
            return None
    # 兼容旧双注释格式
    if MD_START in inner and MD_END in inner:
        start = inner.find(MD_START) + len(MD_START)
        end = inner.find(MD_END)
        if end > start:
            return inner[start:end].strip("\n")
    return None


def md_to_html(text: str) -> str:
    if not text.strip():
        return ""
    if md_lib is None:
        raise RuntimeError("缺少 markdown 库，请 pip install markdown")
    # tables / nl2br / fenced_code：粘贴常见 Markdown（含表格、换行）都能正确出 HTML
    return md_lib.markdown(
        text,
        extensions=[
            "tables",
            "fenced_code",
            "sane_lists",
            "smarty",
            "nl2br",
        ],
        output_format="html5",
    )


def _panel_html(lang: str, md_text: str, *, hidden: bool = False) -> str:
    hidden_attr = " hidden" if hidden else ""
    raw = md_text or ""
    rendered = md_to_html(raw) if raw.strip() else "<p></p>"
    rendered = rendered.replace("<table>", '<table class="legalTable">')
    # base64 单行注释：避免 Markdown 里的 --- 截断 HTML 注释导致「新旧叠在一起」
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return (
        f'<div class="legalPanel" data-lang="{lang}"{hidden_attr}>\n'
        f"<!--EKILDAR_MD_B64:{b64}-->\n"
        f"{rendered}\n"
        f"</div>\n"
    )


def build_legal_html_body(en_md: str, zh_md: str) -> str:
    return (
        _panel_html("en", en_md or "_Empty._")
        + "\n"
        + _panel_html("zh", zh_md or "_空_", hidden=True)
    )


def rewrite_legal_file(slug: str, doc_type: str) -> bool:
    """把已有条款按新格式重写（去掉会露出来的 Markdown 原文）。"""
    legal = get_legal(slug, doc_type)
    if not legal.get("has_custom"):
        return False
    save_legal(slug, doc_type, legal["en"], legal["zh"], legal["app_name"])
    return True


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
