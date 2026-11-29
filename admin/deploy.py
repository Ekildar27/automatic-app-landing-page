"""推送：① GitHub；② 阿里云同步「已在 GitHub 上的 commit」并 build（不传本机脏文件）。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "deploy.local.yml"
EXAMPLE_PATH = ROOT / "deploy.local.yml.example"


def load_config() -> dict[str, Any]:
    if CONFIG_PATH.exists():
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    if EXAMPLE_PATH.exists():
        return yaml.safe_load(EXAMPLE_PATH.read_text(encoding="utf-8")) or {}
    return {}


def git_status() -> str:
    return _run(["git", "status", "--short"], cwd=ROOT)


def deploy_kdns(message: str) -> str:
    cfg = load_config().get("kdns") or {}
    remote = cfg.get("remote", "origin")
    branch = cfg.get("branch", "master")
    msg = (message or "Update apps via admin panel").strip()

    lines: list[str] = []
    status = git_status()
    if not status.strip():
        lines.append("工作区干净，跳过 commit，直接 push。")
    else:
        lines.append("变更：\n" + status)
        _run(["git", "add", "-A"], cwd=ROOT)
        staged = _run(["git", "diff", "--cached", "--name-only"], cwd=ROOT)
        if staged.strip():
            _run(["git", "commit", "-m", msg], cwd=ROOT)
            lines.append(f"已 commit: {msg}")
        else:
            lines.append("无 staged 文件，跳过 commit。")

    push_out = _run(["git", "push", remote, branch], cwd=ROOT)
    lines.append(f"已 push {remote}/{branch}")
    if push_out.strip():
        lines.append(push_out)
    lines.append("GitHub Actions → https://ekildar.kdns.fr （约 1～2 分钟）")
    return "\n".join(lines)


def deploy_biz() -> str:
    """用 GitHub 上已有的 commit 更新服务器源码并 build（不是把本机未提交目录拷上去）。"""
    cfg = load_config()
    kdns = cfg.get("kdns") or {}
    biz = cfg.get("biz") or {}
    if biz.get("enabled") is False:
        raise RuntimeError("deploy.local.yml 中 biz.enabled=false")

    remote = kdns.get("remote", "origin")
    branch = kdns.get("branch", "master")
    host = biz.get("host")
    user = biz.get("user", "root")
    port = str(biz.get("port", 22))
    repo_path = biz.get("repo_path")
    build_cmd = biz.get("build_cmd")
    if not host or not repo_path or not build_cmd:
        raise RuntimeError("请配置 deploy.local.yml 的 biz.host / repo_path / build_cmd")

    # 对齐远程跟踪分支（与 GitHub 一致）
    _run(["git", "fetch", remote, branch], cwd=ROOT)
    ref = f"{remote}/{branch}"

    remote_script = (
        f"set -euo pipefail; "
        f"tmp=$(mktemp -d); "
        f"tar xf - -C \"$tmp\"; "
        f"mkdir -p {repo_path}; "
        f"rsync -a --delete "
        f"--exclude '.bundle/' --exclude '.jekyll-cache/' --exclude '_site/' "
        f"\"$tmp\"/ {repo_path}/; "
        f"rm -rf \"$tmp\"; "
        f"cd {repo_path}; "
        f"{build_cmd}"
    )

    archive = subprocess.Popen(
        ["git", "archive", "--format=tar", ref],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    ssh_cmd = _ssh_base(user, host, port, biz) + [remote_script]
    result = subprocess.run(
        ssh_cmd,
        cwd=ROOT,
        stdin=archive.stdout,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if archive.stdout:
        archive.stdout.close()
    arch_err = archive.wait()
    if arch_err != 0:
        err = (archive.stderr.read() if archive.stderr else b"").decode()
        raise RuntimeError(f"git archive 失败: {err}")
    if result.returncode != 0:
        raise RuntimeError(
            f"服务器同步/构建失败 ({result.returncode})\n"
            f"{(result.stdout or '') + (result.stderr or '')}".strip()
        )

    out = ((result.stdout or "") + (result.stderr or "")).strip()
    return (
        f"已用 {ref}（与 GitHub 同内容）更新 {user}@{host}:{repo_path}\n"
        f"并完成 build → https://ekildar.biz\n"
        f"{out}"
    ).strip()


def _ssh_base(user: str, host: str, port: str, cfg: dict[str, Any]) -> list[str]:
    ssh_key = cfg.get("ssh_key") or ""
    ssh_key = os.path.expanduser(ssh_key) if ssh_key else ""
    password = cfg.get("ssh_password") or os.environ.get("EKILDAR_SSH_PASSWORD") or ""

    base = [
        "ssh",
        "-p",
        port,
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]
    if ssh_key and Path(ssh_key).exists():
        return [*base, "-i", ssh_key, "-o", "BatchMode=yes", f"{user}@{host}"]
    if password and shutil.which("sshpass"):
        return [
            "sshpass",
            "-p",
            password,
            *base,
            f"{user}@{host}",
        ]
    return [*base, "-o", "BatchMode=yes", f"{user}@{host}"]


def _run(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: int = 120,
) -> str:
    safe = [
        "***" if (i > 0 and cmd[i - 1] == "-p" and cmd[0] == "sshpass") else c
        for i, c in enumerate(cmd)
    ]
    result = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    combined = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise RuntimeError(
            f"命令失败 ({result.returncode}): {' '.join(safe)}\n{combined.strip()}"
        )
    return combined.strip()
