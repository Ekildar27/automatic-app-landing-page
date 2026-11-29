"""推送：① GitHub；② 阿里云同步 GitHub 上的 commit 并 build（服务器无需 .git）。"""
from __future__ import annotations

import io
import os
import subprocess
import tarfile
import tempfile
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
    """
    不再在服务器上 git pull（该目录本来就没有 .git）。
    流程：fetch GitHub 跟踪分支 → 打 tar → SSH 解压到 repo_path → jekyll build。
    """
    cfg = load_config()
    kdns = cfg.get("kdns") or {}
    biz = cfg.get("biz") or {}
    if biz.get("enabled") is False:
        raise RuntimeError("deploy.local.yml 中 biz.enabled=false")

    remote = kdns.get("remote", "origin")
    branch = kdns.get("branch", "master")
    host = biz.get("host")
    user = biz.get("user", "root")
    port = int(biz.get("port", 22))
    repo_path = biz.get("repo_path")
    build_cmd = biz.get("build_cmd")
    if not host or not repo_path or not build_cmd:
        raise RuntimeError("请配置 deploy.local.yml 的 biz.host / repo_path / build_cmd")

    _run(["git", "fetch", remote, branch], cwd=ROOT)
    # 有本地未提交改动时，用工作区打包，避免「面板已保存但线上仍是旧条款」
    dirty = bool(git_status().strip())
    if dirty:
        # 把工作区（含未 commit）打成临时 tree 再 archive
        _run(["git", "add", "-A"], cwd=ROOT)
        tree = _run(["git", "write-tree"], cwd=ROOT)
        tar_bytes = subprocess.check_output(
            ["git", "archive", "--format=tar", tree],
            cwd=ROOT,
        )
        # 恢复暂存区到推送前状态（不留下误 add）；用 reset 混合模式保留文件
        subprocess.run(
            ["git", "reset", "-q"],
            cwd=ROOT,
            check=False,
            capture_output=True,
        )
        ref = f"working-tree:{tree[:8]}"
    else:
        ref = f"{remote}/{branch}"
        tar_bytes = subprocess.check_output(
            ["git", "archive", "--format=tar", ref],
            cwd=ROOT,
        )

    remote_script = f"""set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tar xf - -C "$tmp"
mkdir -p {repo_path}
rsync -a --delete \\
  --exclude '.bundle/' --exclude 'vendor/' --exclude '.jekyll-cache/' --exclude '_site/' \\
  "$tmp"/ {repo_path}/
cd {repo_path}
# 若 gem 缺失则安装（一般只首次或 vendor 被清掉时）
bundle check >/dev/null 2>&1 || bundle install --path vendor/bundle
{build_cmd}
"""

    out = _ssh_exec(
        host=host,
        port=port,
        user=user,
        password=str(biz.get("ssh_password") or os.environ.get("EKILDAR_SSH_PASSWORD") or ""),
        key_path=biz.get("ssh_key") or "",
        command=remote_script,
        stdin_bytes=tar_bytes,
        timeout=300,
    )

    return (
        f"已用 {ref} 更新 {user}@{host}:{repo_path}（未使用服务器 git pull）\n"
        f"build 完成 → https://ekildar.biz\n"
        f"{out}"
    ).strip()


def _ssh_exec(
    *,
    host: str,
    port: int,
    user: str,
    password: str,
    key_path: str,
    command: str,
    stdin_bytes: bytes | None = None,
    timeout: int = 300,
) -> str:
    try:
        import paramiko
    except ImportError as exc:
        raise RuntimeError(
            "缺少 paramiko。请执行: pip install paramiko\n"
            "然后重启 python admin/run.py"
        ) from exc

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    connect_kwargs: dict[str, Any] = {
        "hostname": host,
        "port": port,
        "username": user,
        "timeout": 30,
        "allow_agent": True,
        "look_for_keys": True,
    }
    key_path = os.path.expanduser(key_path) if key_path else ""
    if password:
        connect_kwargs["password"] = password
    if key_path and Path(key_path).exists():
        connect_kwargs["key_filename"] = key_path

    try:
        client.connect(**connect_kwargs)
    except Exception as exc:  # noqa: BLE001
        # 密钥失败时纯密码再试一次
        if password:
            connect_kwargs.pop("key_filename", None)
            connect_kwargs["look_for_keys"] = False
            connect_kwargs["allow_agent"] = False
            try:
                client.connect(**connect_kwargs)
            except Exception as exc2:  # noqa: BLE001
                raise RuntimeError(f"SSH 连接失败: {exc2}") from exc2
        else:
            raise RuntimeError(f"SSH 连接失败: {exc}") from exc

    try:
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        chan = stdin.channel
        if stdin_bytes is not None:
            # 分块写入，避免大包卡住
            view = memoryview(stdin_bytes)
            chunk = 32 * 1024
            for i in range(0, len(view), chunk):
                chan.sendall(view[i : i + chunk])
        chan.shutdown_write()
        out = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = chan.recv_exit_status()
        combined = (out + err).strip()
        if code != 0:
            raise RuntimeError(f"远程命令失败 ({code})\n{combined}")
        return combined
    finally:
        client.close()


def _run(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: int = 120,
) -> str:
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
            f"命令失败 ({result.returncode}): {' '.join(cmd)}\n{combined.strip()}"
        )
    return combined.strip()
