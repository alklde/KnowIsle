from __future__ import annotations

import json
from urllib.parse import quote, urlparse

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import decode_body, fetch_response
from app.core.config import settings

_TEXT_SUFFIXES = (".md", ".mdx", ".rst", ".txt", ".adoc")
_MAX_FILES = 20
_MAX_FILE_BYTES = 200_000


def _project_path(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/")
    for suffix in ("/-/tree/", "/tree/"):
        if suffix in path:
            path = path.split(suffix)[0]
    if not path:
        raise CollectorError("GitLab URL must include a project path")
    return path


async def collect_gitlab(
    url: str,
    *,
    token: str = "",
    branch: str = "",
    path: str = "",
    base_url: str = "",
    transport=None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    project = _project_path(url)
    api_base = (base_url or settings.gitlab_base_url).rstrip("/")
    headers = {"PRIVATE-TOKEN": token or settings.gitlab_token} if (token or settings.gitlab_token) else {}
    params = {"ref": branch} if branch else {}
    project_quoted = quote(project, safe="")

    async def api(path_suffix: str) -> tuple[str, str, bytes]:
        target = f"{api_base}/api/v4/projects/{project_quoted}{path_suffix}"
        try:
            return await fetch_response(
                target,
                headers=headers,
                params=params,
                transport=transport,
                allow_private=allow_private,
                validate=validate,
            )
        except Exception as exc:  # noqa: BLE001
            raise CollectorError(f"GitLab API request failed: {exc}") from exc

    _, content_type, project_body = await api("")
    try:
        info = json.loads(decode_body(content_type, project_body))
    except Exception as exc:  # noqa: BLE001
        raise CollectorError("GitLab returned an invalid project response") from exc
    ref = branch or info.get("default_branch") or "main"
    tree_url = f"/repository/tree?recursive=true&per_page=100&ref={quote(ref)}"
    _, tree_type, tree_body = await api(tree_url)
    try:
        tree = json.loads(decode_body(tree_type, tree_body))
    except Exception as exc:  # noqa: BLE001
        raise CollectorError("GitLab returned an invalid tree response") from exc

    files = [
        item
        for item in tree
        if item.get("type") == "blob"
        and item.get("path", "").lower().endswith(_TEXT_SUFFIXES)
        and (not path or item["path"].startswith(path.strip("/")))
    ][:_MAX_FILES]
    if not files:
        raise CollectorError("no Markdown or text files found in the repository")

    blocks: list[str] = []
    for item in files:
        _, raw_type, raw_body = await api(
            f"/repository/files/{quote(item['path'], safe='')}/raw?ref={quote(ref)}"
        )
        body = decode_body(raw_type, raw_body)[:_MAX_FILE_BYTES]
        blocks.append(f"# {item['path']}\n\n{body}")

    return CollectedDocument(
        title=info.get("name") or project,
        text="\n\n".join(blocks),
        source_type="gitlab",
        source_uri=url,
        metadata={
            "project": project,
            "branch": ref,
            "path": path,
            "files": [item["path"] for item in files],
        },
        warnings=[],
    )


__all__ = ["collect_gitlab"]
