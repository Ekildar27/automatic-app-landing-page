"""本机 App 落地页管理面板。"""
from __future__ import annotations

from flask import Flask, flash, redirect, render_template, request, url_for

import deploy as deploy_mod
import siteio

app = Flask(__name__)
app.secret_key = "ekildar-local-admin-only"


DEVICE_COLORS = ["black", "blue", "yellow", "coral", "white"]


@app.get("/")
def index():
    apps = siteio.list_apps()
    status = ""
    try:
        status = deploy_mod.git_status()
    except Exception as exc:  # noqa: BLE001
        status = f"(无法读取 git status: {exc})"
    return render_template(
        "index.html",
        apps=apps,
        git_status=status,
        config_exists=deploy_mod.CONFIG_PATH.exists(),
    )


@app.route("/apps/new", methods=["GET", "POST"])
def app_new():
    if request.method == "POST":
        return _save_app_from_form(create=True)
    return render_template(
        "edit_app.html",
        app=None,
        device_colors=DEVICE_COLORS,
        is_new=True,
    )


@app.route("/apps/<slug>/edit", methods=["GET", "POST"])
def app_edit(slug: str):
    existing = siteio.get_app(slug)
    if not existing:
        flash(f"未找到 App：{slug}", "error")
        return redirect(url_for("index"))
    if request.method == "POST":
        return _save_app_from_form(create=False, slug=slug)
    return render_template(
        "edit_app.html",
        app=existing,
        device_colors=DEVICE_COLORS,
        is_new=False,
    )


@app.post("/apps/<slug>/delete")
def app_delete(slug: str):
    confirm = (request.form.get("confirm") or "").strip()
    if confirm != slug:
        flash(f"请输入 slug「{slug}」确认删除", "error")
        return redirect(url_for("app_edit", slug=slug))
    try:
        removed = siteio.delete_app(slug)
        flash("已删除：\n" + "\n".join(removed), "ok")
        return redirect(url_for("index"))
    except Exception as exc:  # noqa: BLE001
        flash(str(exc), "error")
        return redirect(url_for("index"))


@app.route("/apps/<slug>/legal/<doc_type>", methods=["GET", "POST"])
def legal_edit(slug: str, doc_type: str):
    if doc_type not in ("privacy", "terms"):
        flash("文档类型无效", "error")
        return redirect(url_for("index"))
    existing_app = siteio.get_app(slug)
    if not existing_app:
        flash(f"未找到 App：{slug}", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        try:
            siteio.save_legal(
                slug,
                doc_type,
                request.form.get("en", ""),
                request.form.get("zh", ""),
                existing_app["app_name"],
            )
            flash(f"已保存 {slug} / {doc_type}", "ok")
            return redirect(url_for("legal_edit", slug=slug, doc_type=doc_type))
        except Exception as exc:  # noqa: BLE001
            flash(str(exc), "error")

    legal = siteio.get_legal(slug, doc_type)
    return render_template("edit_legal.html", legal=legal)


@app.route("/deploy", methods=["GET", "POST"])
def deploy():
    log = ""
    if request.method == "POST":
        to_kdns = request.form.get("kdns") == "1"
        to_biz = request.form.get("biz") == "1"
        message = request.form.get("message", "").strip()
        if not to_kdns and not to_biz:
            flash("请至少勾选一个目标", "error")
        else:
            parts: list[str] = []
            try:
                if to_kdns:
                    parts.append("=== kdns (GitHub Pages) ===\n" + deploy_mod.deploy_kdns(message))
                if to_biz:
                    # biz 依赖仓库已有最新 commit；若同时勾选 kdns，先 push 再 SSH pull
                    parts.append("=== biz (阿里云) ===\n" + deploy_mod.deploy_biz())
                log = "\n\n".join(parts)
                flash("推送完成", "ok")
            except Exception as exc:  # noqa: BLE001
                flash(str(exc), "error")
                log = str(exc)

    status = ""
    try:
        status = deploy_mod.git_status()
    except Exception as exc:  # noqa: BLE001
        status = str(exc)

    return render_template(
        "deploy.html",
        git_status=status,
        log=log,
        config_exists=deploy_mod.CONFIG_PATH.exists(),
        config=deploy_mod.load_config(),
    )


def _save_app_from_form(*, create: bool, slug: str | None = None):
    form_slug = (request.form.get("slug") or slug or "").strip().lower()
    app_name = request.form.get("app_name", "").strip()
    ios_app_id = request.form.get("ios_app_id", "").strip()
    app_description = request.form.get("app_description", "").strip()
    app_description_zh = request.form.get("app_description_zh", "").strip()
    device_color = request.form.get("device_color", "black").strip()
    ios_app_country = request.form.get("ios_app_country", "us").strip() or "us"

    titles = request.form.getlist("feature_title")
    descs = request.form.getlist("feature_description")
    icons = request.form.getlist("feature_icon")
    features = []
    for i, title in enumerate(titles):
        title = title.strip()
        if not title:
            continue
        features.append(
            {
                "title": title,
                "description": (descs[i] if i < len(descs) else "").strip(),
                "fontawesome_icon_name": (icons[i] if i < len(icons) else "star").strip()
                or "star",
            }
        )

    if not form_slug or not app_name or not ios_app_id:
        flash("slug、名称、ios_app_id 必填", "error")
        return redirect(request.url)

    if create and siteio.get_app(form_slug):
        flash(f"slug 已存在：{form_slug}", "error")
        return redirect(url_for("app_new"))

    try:
        siteio.save_app(
            form_slug,
            app_name=app_name,
            ios_app_id=ios_app_id,
            app_description=app_description,
            app_description_zh=app_description_zh,
            device_color=device_color,
            ios_app_country=ios_app_country,
            features=features,
            create_legal=True,
        )
        flash(f"已保存 {form_slug}", "ok")
        return redirect(url_for("app_edit", slug=form_slug))
    except Exception as exc:  # noqa: BLE001
        flash(str(exc), "error")
        return redirect(request.url)
