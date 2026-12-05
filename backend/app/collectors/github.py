from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import decode_body, fetch_response
from app.core.config import settings

GITHUB_API = "https://api.github.com"
MAX_FILES = 20
MAX_FILE_BYTES = 200_000
MAX_TEXT_CHARS = 5_000_000
_DOC_SUFFIXES = {".md", ".mdx", ".rst", ".txt", ".adoc"}
_SKIP_PARTS = {"node_modules", ".git", "dist", "build", "vendor", "__pycache__"}


def parse_repo_url(url: str) -> tuple[str, str, str | None, str]:
    parsed = urlparse(url)
    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        raise CollectorError("GitHub 采集仅支持 github.com 仓库链接")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise CollectorError("链接中缺少 owner/repo")
    owner = parts[0]
    repo = parts[1].removesuffix(".git")
    branch: str | None = None
    path = ""
    if len(parts) >= 4 and parts[2] == "tree":
        branch = parts[3]
        path = "/".join(parts[4:])
    return owner, repo, branch, path


def _headers(token: str, accept: str) -> dict[str, str]:
    headers = {
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def _fetch_json(
    url: str,
    *,
    token: str,
    transport: httpx.AsyncBaseTransport | None,
    allow_private: bool,
    validate: bool,
) -> Any:
    _, content_type, body = await fetch_response(
        url,
        headers=_headers(token, "application/vnd.github+json"),
        transport=transport,
        allow_private=allow_private,
        validate=validate,
    )
    return json.loads(decode_body(content_type, body))


async def _fetch_raw(
    url: str,
    *,
    token: str,
    transport: httpx.AsyncBaseTransport | None,
    allow_private: bool,
    validate: bool,
) -> str:
    _, content_type, body = await fetch_response(
        url,
        headers=_headers(token, "application/vnd.github.raw"),
        transport=transport,
        allow_private=allow_private,
        validate=validate,
        max_bytes=MAX_FILE_BYTES,
    )
    return decode_body(content_type, body)


async def collect_github(
    url: str,
    *,
    token: str = "",
    branch: str = "",
    path: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    owner, repo, url_branch, url_path = parse_repo_url(url)
    prefix = (path or url_path).strip("/")
    ref = (branch or url_branch or "").strip()
    token = token or settings.github_token
    warnings: list[str] = []
    sections: list[str] = []
    files: list[str] = []

    try:
        if not ref:
            repo_info = await _fetch_json(
                f"{GITHUB_API}/repos/{owner}/{repo}",
                token=token,
                transport=transport,
                allow_private=allow_private,
                validate=validate,
            )
            ref = repo_info.get("default_branch") or "main"
        try:
            readme = await _fetch_raw(
                f"{GITHUB_API}/repos/{owner}/{repo}/readme",
                token=token,
                transport=transport,
                allow_private=allow_private,
                validate=validate,
            )
            if readme.strip():
                sections.append(f"# {owner}/{repo} README\n\n{readme.strip()}")
                files.append("README")
        except CollectorError as exc:
            warnings.append(f"未读取到 README：{exc}")

        tree = await _fetch_json(
            f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/{quote(ref)}?recursive=1",
            token=token,
            transport=transport,
            allow_private=allow_private,
            validate=validate,
        )
        entries = tree.get("tree") or []
        if tree.get("truncated"):
            warnings.append("仓库文件树被 GitHub 截断，仅采集前 20 个文档")
        selected = []
        for entry in entries:
            entry_path = entry.get("path") or ""
            if entry.get("type") != "blob":
                continue
            if any(part in _SKIP_PARTS for part in entry_path.split("/")):
                continue
            if entry_path.rsplit(".", 1)[-1].lower() not in {
                suffix.lstrip(".") for suffix in _DOC_SUFFIXES
            }:
                continue
            if prefix and not entry_path.startswith(prefix):
                continue
            if entry_path.rsplit("/", 1)[-1].upper().startswith("README"):
                continue
            selected.append(entry_path)
        selected.sort()
        for item_path in selected[:MAX_FILES]:
            try:
                content = await _fetch_raw(
                    f"{GITHUB_API}/repos/{owner}/{repo}/contents/{quote(item_path)}"
                    f"?ref={quote(ref)}",
                    token=token,
                    transport=transport,
                    allow_private=allow_private,
                    validate=validate,
                )
                if content.strip():
                    sections.append(f"## {item_path}\n\n{content.strip()}")
                    files.append(item_path)
            except (CollectorError, httpx.HTTPError) as exc:
                warnings.append(f"跳过 {item_path}：{exc}")
        if len(selected) > MAX_FILES:
            warnings.append(f"仓库文档较多，仅采集前 {MAX_FILES} 个文件")
    except CollectorError as exc:
        if "HTTP 403" in str(exc):
            raise CollectorError(
                "GitHub API 返回 403，可能触发速率限制；请配置 GITHUB_TOKEN 后重试"
            ) from exc
        raise

    if not sections:
        raise CollectorError("仓库中没有可采集的 Markdown / 文本文件")
    return CollectedDocument(
        title=f"{owner}/{repo}",
        text="\n\n".join(sections)[:MAX_TEXT_CHARS],
        source_type="github",
        source_uri=f"https://github.com/{owner}/{repo}",
        metadata={
            "owner": owner,
            "repo": repo,
            "branch": ref,
            "path": prefix,
            "files": files,
        },
        warnings=warnings,
    )
