"""Metadata parsing and deterministic project family clustering for Memdex Studio."""
from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import time

from . import project as projects
from .board import read_db
from .store import Store

_CACHE_TTL = 45.0
_META_CACHE: dict[str, tuple[float, dict]] = {}

GENERIC_NAMES = frozenset({
    "app", "apps", "bin", "build", "client", "code", "codex", "data", "demo", "dev", "dist",
    "doc", "docs", "documents", "default", "default-workspace", "e2e", "e2e2", "e2e3",
    "example", "examples", "frontend", "backend", "games", "git", "history", "home",
    "lib", "local", "main", "master", "new-chat", "original", "original-repository",
    "out", "output", "outputs", "pkg", "project", "projects", "public", "qa", "repo",
    "root", "sandbox", "scratch", "scratchpad", "server", "skills", "source", "src",
    "study", "temp", "test", "tests", "tmp", "tools", "web", "work", "workspace", "작업",
})

CONTAINER_DIR_NAMES = frozenset({
    "dev", "development", "projects", "workspace", "workspaces", "repos", "repositories",
    "games", "apps", "tools", "skills", "study", "career", "documents", "desktop", "users",
    "program files", "program files (x86)", "onedrive", "codex",
})

TEMP_PATH_PATTERNS = (
    re.compile(r"[\\/]appdata[\\/]local[\\/]temp[\\/]", re.I),
    re.compile(r"[\\/]scratchpad[\\/]", re.I),
    re.compile(r"[\\/]\.qa[\\/]", re.I),
    re.compile(r"[\\/]_verification[\\/]", re.I),
    re.compile(r"[\\/]documents[\\/]codex[\\/]20\d\d-\d\d-\d\d[\\/]", re.I),
    re.compile(r"[\\/]default-workspace$", re.I),
    re.compile(r"[\\/]seed-test-", re.I),
    re.compile(r"[\\/]tmp[\\/]", re.I),
    # A desktop agent app's folder for a chat that was given no project: one per chat, named by the day.
    re.compile(r"[\\/]scratch-20\d\d-\d\d-\d\d-[0-9a-f]{4,}$", re.I),
)

_SUFFIX_RE = re.compile(
    r"(?:"
    r"[-_.](?:p\d+(?:\.\d+)*|v\d+(?:\.\d+)*|r\d+|alpha\d*|beta\d*|rc\d*)"
    r"|[-_](?:20\d{6}|\d{4}-\d{2}-\d{2}|\d{4})"
    r"|[-_](?:src|source|brief|next|copy|backup|bak|old|new|work|dev|main|master|draft|tmp|temp|dist|build|test|tests|qa)"
    r"|[-_]qa[-_].*"
    r")+$",
    re.I,
)


def _norm_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _read_text_head(path: Path, limit: int = 16384) -> str:
    try:
        with path.open("rb") as fh:
            return fh.read(limit).decode("utf-8", "replace")
    except OSError:
        return ""


def normalize_git_remote(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    raw = re.sub(r"\.git/?$", "", raw, flags=re.I)
    m = re.match(r"^(?:ssh://)?(?:[^@/\s]+@)?([^:/\s]+)[:/](.+)$", raw)
    if raw.startswith(("http://", "https://", "git://")):
        stripped = re.sub(r"^[a-z]+://(?:[^@/\s]+@)?", "", raw, flags=re.I)
        return stripped.strip("/").lower()
    if m:
        return f"{m.group(1)}/{m.group(2).lstrip('/')}".strip("/").lower()
    return raw.lower()


def _git_config_path(root: Path) -> Path | None:
    dot_git = root / ".git"
    try:
        if dot_git.is_dir():
            cfg = dot_git / "config"
            return cfg if cfg.is_file() else None
        if dot_git.is_file():
            head = _read_text_head(dot_git, 512).strip()
            if head.lower().startswith("gitdir:"):
                gitdir = Path(head.split(":", 1)[1].strip())
                if not gitdir.is_absolute():
                    gitdir = (root / gitdir).resolve()
                commondir = gitdir / "commondir"
                if commondir.is_file():
                    rel = _read_text_head(commondir, 512).strip()
                    common = (gitdir / rel).resolve() if rel else gitdir
                    cfg = common / "config"
                    if cfg.is_file():
                        return cfg
                cfg = gitdir / "config"
                return cfg if cfg.is_file() else None
    except OSError:
        return None
    return None


def _parse_git_remote(root: Path) -> str:
    cfg = _git_config_path(root)
    if not cfg:
        return ""
    text = _read_text_head(cfg, 32768)
    in_origin = False
    fallback = ""
    in_any_remote = False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        if s.startswith("[") and s.endswith("]"):
            low = s.lower()
            in_origin = low == '[remote "origin"]'
            in_any_remote = low.startswith('[remote "')
            continue
        if "=" in s and (in_origin or in_any_remote):
            k, v = s.split("=", 1)
            if k.strip().lower() == "url":
                norm = normalize_git_remote(v)
                if in_origin and norm:
                    return norm
                if not fallback and norm:
                    fallback = norm
    return fallback


def _parse_manifest(root: Path) -> tuple[str, list[str]]:
    name = ""
    stack: list[str] = []

    pkg = root / "package.json"
    if pkg.is_file():
        stack.append("node")
        try:
            doc = json.loads(_read_text_head(pkg, 32768))
            if isinstance(doc, dict):
                raw_name = doc.get("name")
                if isinstance(raw_name, str) and raw_name.strip():
                    name = raw_name.strip().split("/")[-1]
                deps = {**(doc.get("dependencies") or {}), **(doc.get("devDependencies") or {})}
                if isinstance(deps, dict):
                    if "electron" in deps:
                        stack.append("electron")
                    elif "next" in deps:
                        stack.append("next")
                    elif "react" in deps:
                        stack.append("react")
                    elif "vite" in deps:
                        stack.append("vite")
        except (ValueError, TypeError, AttributeError):
            pass

    pyproj = root / "pyproject.toml"
    if pyproj.is_file():
        stack.append("python")
        text = _read_text_head(pyproj, 16384)
        m = re.search(r'(?m)^\s*name\s*=\s*["\']([^"\']+)["\']', text)
        if m and not name:
            name = m.group(1).strip()
    elif (root / "requirements.txt").is_file() or (root / "setup.py").is_file():
        stack.append("python")

    cargo = root / "Cargo.toml"
    if cargo.is_file():
        stack.append("rust")
        m = re.search(r'(?m)^\s*name\s*=\s*["\']([^"\']+)["\']', _read_text_head(cargo, 8192))
        if m and not name:
            name = m.group(1).strip()

    gomod = root / "go.mod"
    if gomod.is_file():
        stack.append("go")
        m = re.search(r"(?m)^\s*module\s+(\S+)", _read_text_head(gomod, 4096))
        if m and not name:
            name = m.group(1).strip().rstrip("/").split("/")[-1]

    if (root / "SKILL.md").is_file() or (root / "skills").is_dir():
        stack.append("skills")

    return name, stack[:3]


def canonical_slug(raw: str) -> str:
    text = (raw or "").strip().lower()
    if not text:
        return ""
    text = text.replace("_", "-").replace(" ", "-")
    text = re.sub(r"[^a-z0-9가-힣.\-]+", "-", text).strip("-.")
    # Strip trailing version/phase/branch/copy/qa suffixes repeatedly.
    for _ in range(3):
        next_text = _SUFFIX_RE.sub("", text).strip("-.")
        if not next_text or next_text == text:
            break
        text = next_text
    return text


def _is_temp_path(path: str) -> bool:
    return any(p.search(path) for p in TEMP_PATH_PATTERNS)


def inspect_folder(folder: str) -> dict:
    key = _norm_path(folder)
    now = time.monotonic()
    cached = _META_CACHE.get(key)
    if cached and now - cached[0] < _CACHE_TTL:
        return cached[1]

    root = Path(folder)
    exists = False
    try:
        exists = root.is_dir()
    except OSError:
        exists = False

    git_remote = ""
    manifest = ""
    stack: list[str] = []
    if exists:
        git_remote = _parse_git_remote(root)
        manifest, stack = _parse_manifest(root)
        if git_remote and "git" not in stack:
            stack.insert(0, "git")

    meta = {
        "exists": exists,
        "gitRemote": git_remote,
        "manifest": manifest,
        "stack": stack,
    }
    _META_CACHE[key] = (now, meta)
    return meta


def _is_subpath(child: str, parent: str) -> bool:
    if not child or not parent or child == parent:
        return False
    prefix = parent.rstrip("\\/") + os.sep
    return child.startswith(prefix)


def _activity_score(row: dict) -> int:
    return (
        int(row.get("messages", 0)) * 3
        + int(row.get("tasks", 0)) * 3
        + int(row.get("codex", 0)) * 2
        + int(row.get("claude", 0)) * 2
        + int(row.get("antigravity", 0)) * 2
        + int(row.get("gemini", 0)) * 2
    )


GROUP_COLORS = ("", "blue", "indigo", "amber", "emerald", "rose", "violet", "cyan")
_PREFS_ROW_KEY = "project_groups_v1"


def _empty_prefs() -> dict:
    return {"groups": {}, "ungrouped": [], "bucketOverrides": {}, "pinned": []}


def _clean_prefs(raw) -> dict:
    if not isinstance(raw, dict):
        return _empty_prefs()
    groups = {}
    if isinstance(raw.get("groups"), dict):
        for gid, spec in raw["groups"].items():
            if not isinstance(gid, str) or not isinstance(spec, dict):
                continue
            name = str(spec.get("name") or "").strip()[:64]
            color = str(spec.get("color") or "").strip().lower()
            if color not in GROUP_COLORS:
                color = ""
            members = []
            for m in spec.get("members") or ():
                if isinstance(m, str) and m.strip():
                    nk = _norm_path(m.strip())
                    if nk and nk not in members:
                        members.append(nk)
            if name and members:
                groups[gid] = {"name": name, "color": color, "members": members}
    ungrouped = []
    for k in raw.get("ungrouped") or ():
        if isinstance(k, str) and k.strip():
            nk = _norm_path(k.strip())
            if nk and nk not in ungrouped:
                ungrouped.append(nk)
    overrides = {}
    if isinstance(raw.get("bucketOverrides"), dict):
        for k, v in raw["bucketOverrides"].items():
            if isinstance(k, str) and v in ("active", "temp"):
                overrides[_norm_path(k.strip())] = v
    pinned = []
    for k in raw.get("pinned") or ():
        if isinstance(k, str) and k.strip():
            nk = _norm_path(k.strip())
            if nk and nk not in pinned:
                pinned.append(nk)
    return {"groups": groups, "ungrouped": ungrouped, "bucketOverrides": overrides, "pinned": pinned}


def load_prefs(db) -> dict:
    if db is None:
        return _empty_prefs()
    with read_db(db) as conn:
        if conn is None or not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='studio_project_prefs'"
        ).fetchone():
            return _empty_prefs()
        row = conn.execute("SELECT value FROM studio_project_prefs WHERE key=?", (_PREFS_ROW_KEY,)).fetchone()
        if not row:
            return _empty_prefs()
        try:
            return _clean_prefs(json.loads(row[0]))
        except ValueError:
            return _empty_prefs()


def save_prefs(db, prefs: dict) -> dict:
    cleaned = _clean_prefs(prefs)
    with closing(Store(str(db))) as store, store.db as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS studio_project_prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO studio_project_prefs VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (_PREFS_ROW_KEY, json.dumps(cleaned, ensure_ascii=False)),
        )
    return cleaned


def apply_pref_action(db, body: dict) -> dict:
    """Apply a manual project grouping/organization action and return updated prefs."""
    if not isinstance(body, dict):
        raise ValueError("Invalid project preference request.")
    op = str(body.get("op") or "get").strip()
    prefs = load_prefs(db)
    if op == "get":
        return prefs

    def _remove_from_all_groups(keys_set: set[str]):
        empty = []
        for gid, spec in prefs["groups"].items():
            spec["members"] = [m for m in spec["members"] if m not in keys_set]
            if not spec["members"]:
                empty.append(gid)
        for gid in empty:
            del prefs["groups"][gid]

    if op == "merge":
        raw_sources = body.get("sources") if isinstance(body.get("sources"), list) else [body.get("source")]
        raw_targets = body.get("targets") if isinstance(body.get("targets"), list) else [body.get("target")]
        sources = [_norm_path(s) for s in raw_sources if isinstance(s, str) and s.strip()]
        targets = [_norm_path(t) for t in raw_targets if isinstance(t, str) and t.strip()]
        if not sources or not targets:
            raise ValueError("Choose source and target projects to group.")
        target_set = set(targets)
        source_set = set(sources)
        if source_set == target_set:
            return prefs
        # Find if target already belongs to a custom group.
        target_gid = next((gid for gid, spec in prefs["groups"].items() if any(t in spec["members"] for t in targets)), None)
        _remove_from_all_groups(source_set - target_set)
        if target_gid and target_gid in prefs["groups"]:
            members = prefs["groups"][target_gid]["members"]
            for k in [*targets, *sources]:
                if k not in members:
                    members.append(k)
        else:
            _remove_from_all_groups(target_set)
            gid = "custom:" + secrets.token_hex(6)
            default_name = str(body.get("name") or "").strip()[:64] or Path(targets[0]).name or "Group"
            color = str(body.get("color") or "").strip().lower()
            if color not in GROUP_COLORS:
                color = ""
            combined = []
            for k in [*targets, *sources]:
                if k not in combined:
                    combined.append(k)
            prefs["groups"][gid] = {"name": default_name, "color": color, "members": combined}
        merged_all = source_set | target_set
        prefs["ungrouped"] = [k for k in prefs["ungrouped"] if k not in merged_all]
        return save_prefs(db, prefs)

    if op == "create_group":
        name = str(body.get("name") or "").strip()[:64]
        if not name:
            raise ValueError("Enter a group name.")
        members = [_norm_path(m) for m in (body.get("members") or ()) if isinstance(m, str) and m.strip()]
        members = list(dict.fromkeys(members))
        if not members:
            raise ValueError("Select at least one project for the group.")
        color = str(body.get("color") or "").strip().lower()
        if color not in GROUP_COLORS:
            color = ""
        mset = set(members)
        _remove_from_all_groups(mset)
        prefs["ungrouped"] = [k for k in prefs["ungrouped"] if k not in mset]
        gid = "custom:" + secrets.token_hex(6)
        prefs["groups"][gid] = {"name": name, "color": color, "members": members}
        return save_prefs(db, prefs)

    if op == "update_group":
        gid = str(body.get("id") or "").strip()
        if gid not in prefs["groups"]:
            raise ValueError("Group not found.")
        spec = prefs["groups"][gid]
        if "name" in body:
            name = str(body["name"] or "").strip()[:64]
            if not name:
                raise ValueError("Enter a group name.")
            spec["name"] = name
        if "color" in body:
            color = str(body["color"] or "").strip().lower()
            spec["color"] = color if color in GROUP_COLORS else ""
        if "members" in body and isinstance(body["members"], list):
            members = list(dict.fromkeys(_norm_path(m) for m in body["members"] if isinstance(m, str) and m.strip()))
            if not members:
                del prefs["groups"][gid]
            else:
                mset = set(members)
                for other_gid, other_spec in list(prefs["groups"].items()):
                    if other_gid != gid:
                        other_spec["members"] = [m for m in other_spec["members"] if m not in mset]
                        if not other_spec["members"]:
                            del prefs["groups"][other_gid]
                spec["members"] = members
                prefs["ungrouped"] = [k for k in prefs["ungrouped"] if k not in mset]
        return save_prefs(db, prefs)

    if op == "delete_group":
        gid = str(body.get("id") or "").strip()
        prefs["groups"].pop(gid, None)
        return save_prefs(db, prefs)

    if op == "ungroup":
        key = _norm_path(str(body.get("key") or "").strip())
        if not key:
            raise ValueError("Choose a project to ungroup.")
        _remove_from_all_groups({key})
        if key not in prefs["ungrouped"]:
            prefs["ungrouped"].append(key)
        return save_prefs(db, prefs)

    if op == "restore_auto":
        key = _norm_path(str(body.get("key") or "").strip())
        if key:
            _remove_from_all_groups({key})
            prefs["ungrouped"] = [k for k in prefs["ungrouped"] if k != key]
            prefs["bucketOverrides"].pop(key, None)
        else:
            prefs["groups"] = {}
            prefs["ungrouped"] = []
            prefs["bucketOverrides"] = {}
        return save_prefs(db, prefs)

    if op == "set_bucket":
        raw_keys = body.get("keys") if isinstance(body.get("keys"), list) else [body.get("key")]
        keys = [_norm_path(k) for k in raw_keys if isinstance(k, str) and k.strip()]
        bucket = str(body.get("bucket") or "").strip()
        if bucket not in ("", "active", "temp"):
            raise ValueError("Invalid bucket.")
        for k in keys:
            if bucket:
                prefs["bucketOverrides"][k] = bucket
            else:
                prefs["bucketOverrides"].pop(k, None)
        return save_prefs(db, prefs)

    if op == "toggle_pin":
        key = _norm_path(str(body.get("key") or "").strip())
        if not key:
            raise ValueError("Choose a project.")
        if key in prefs["pinned"]:
            prefs["pinned"] = [k for k in prefs["pinned"] if k != key]
        else:
            prefs["pinned"].append(key)
        return save_prefs(db, prefs)

    raise ValueError(f"Unknown project preference action: {op}")


def annotate_groups(groups: list[dict], db=None, prefs: dict | None = None) -> list[dict]:
    """Parse lightweight project metadata and assign deterministic + manual project clusters."""
    if not groups:
        return []

    active_prefs = _clean_prefs(prefs) if prefs is not None else load_prefs(db)
    ungrouped_set = set(active_prefs["ungrouped"])
    bucket_overrides = active_prefs["bucketOverrides"]
    pinned_set = set(active_prefs["pinned"])
    manual_member_to_gid: dict[str, str] = {}
    for gid, spec in active_prefs["groups"].items():
        for mk in spec["members"]:
            manual_member_to_gid[mk] = gid

    n = len(groups)
    norm_keys = [_norm_path(g.get("key", "")) for g in groups]
    metas: list[dict] = []

    for i, g in enumerate(groups):
        candidates = [c for c in (g.get("checkouts") or []) if c] or [g.get("key", "")]
        best_meta = {"exists": False, "gitRemote": "", "manifest": "", "stack": []}
        for cand in candidates:
            info = inspect_folder(cand)
            if info["exists"]:
                best_meta = info
                if info["gitRemote"] or info["manifest"]:
                    break
        raw_name = g.get("name") or Path(g.get("key", "")).name or g.get("key", "")
        repo_tail = best_meta["gitRemote"].split("/")[-1] if best_meta["gitRemote"] else ""
        all_slugs = {
            s for s in (
                canonical_slug(raw_name),
                canonical_slug(repo_tail),
                canonical_slug(best_meta["manifest"]),
            )
            if s and len(s) >= 4 and s not in GENERIC_NAMES
        }
        slug = canonical_slug(repo_tail or raw_name or best_meta["manifest"])
        is_temp = _is_temp_path(g.get("key", ""))
        activity = _activity_score(g)
        default_cat = "temp" if is_temp else ("archived" if (not best_meta["exists"] and activity == 0) else "active")
        override_cat = bucket_overrides.get(norm_keys[i], "")
        metas.append({
            **best_meta,
            "slug": slug,
            "slugs": all_slugs,
            "rawName": raw_name,
            "temp": is_temp,
            "activity": activity,
            "category": override_cat or default_cat,
            "bucketOverride": override_cat,
        })

    # Detect generic workspace container folders (e.g. C:\Dev, C:\Dev\Games) so they never absorb unrelated projects.
    containers: set[int] = set()
    for i in range(n):
        child_slugs = set()
        child_count = 0
        for j in range(n):
            if i != j and _is_subpath(norm_keys[j], norm_keys[i]):
                child_count += 1
                if metas[j]["slug"] and metas[j]["slug"] != metas[i]["slug"]:
                    child_slugs.add(metas[j]["slug"])
        name_low = metas[i]["rawName"].lower()
        p = Path(norm_keys[i])
        is_drive_or_shallow = len(p.parts) <= 2
        if (name_low in CONTAINER_DIR_NAMES and (child_count >= 1 or is_drive_or_shallow)) or (
            not metas[i]["gitRemote"] and not metas[i]["manifest"] and len(child_slugs) >= 2
        ):
            containers.add(i)
            if not metas[i]["bucketOverride"] and metas[i]["category"] == "active":
                metas[i]["category"] = "workspace"

    # Indices isolated from automatic clustering (containers, manually ungrouped, or assigned to a manual group).
    skip_auto = set(containers) | {
        i for i in range(n) if norm_keys[i] in ungrouped_set or norm_keys[i] in manual_member_to_gid
    }

    # Disjoint-set union for multi-tier automatic clustering.
    parent = list(range(n))
    reasons: dict[int, str] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int, reason: str) -> None:
        if a in skip_auto or b in skip_auto:
            return
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        parent[rb] = ra
        reasons.setdefault(ra, reason)

    # Tier 1: Identical normalized Git remote origin URL.
    by_remote: dict[str, int] = {}
    for i in range(n):
        if i in skip_auto:
            continue
        rem = metas[i]["gitRemote"]
        if rem:
            if rem in by_remote:
                union(by_remote[rem], i, "git-remote")
            else:
                by_remote[rem] = i

    # Tier 2: Identical non-generic manifest package name (package.json / pyproject.toml / Cargo.toml / go.mod).
    by_manifest: dict[str, int] = {}
    for i in range(n):
        if i in skip_auto:
            continue
        man = canonical_slug(metas[i]["manifest"])
        if man and len(man) >= 3 and man not in GENERIC_NAMES:
            if man in by_manifest:
                union(by_manifest[man], i, "manifest")
            else:
                by_manifest[man] = i

    # Tier 3: Any shared canonical project slug across folder name, git repo name, or manifest name.
    by_slug: dict[str, int] = {}
    for i in range(n):
        if i in skip_auto:
            continue
        for slug in sorted(metas[i]["slugs"]):
            if slug in by_slug:
                union(by_slug[slug], i, "name-family")
            else:
                by_slug[slug] = i

    # Tier 4: Subfolder containment inside a non-container project.
    for i in range(n):
        if i in skip_auto:
            continue
        cur_root = find(i)
        cluster_members = [k for k in range(n) if find(k) == cur_root]
        if len(cluster_members) > 1 and not metas[i]["exists"]:
            continue
        ancestors = [
            j for j in range(n)
            if j != i and j not in skip_auto and _is_subpath(norm_keys[i], norm_keys[j])
        ]
        if not ancestors:
            continue
        nearest = max(ancestors, key=lambda j: len(norm_keys[j]))
        if metas[i]["gitRemote"] and metas[nearest]["gitRemote"] and metas[i]["gitRemote"] != metas[nearest]["gitRemote"]:
            continue
        union(nearest, i, "subfolder")

    # Tier 5: Path-segment match for temp/codex-dated folders that contain a real project's slug.
    real_slugs: dict[str, int] = {}
    for i in range(n):
        if i in skip_auto or not metas[i]["exists"] or metas[i]["temp"]:
            continue
        for slug in metas[i]["slugs"]:
            if len(slug) >= 5:
                real_slugs.setdefault(slug, i)
    for i in range(n):
        if i in skip_auto or not metas[i]["temp"]:
            continue
        parts = [canonical_slug(part) for part in Path(norm_keys[i]).parts]
        for part in reversed(parts):
            if part in real_slugs:
                union(real_slugs[part], i, "path-match")
                break

    # Build buckets combining automatic clusters and user-defined manual custom groups.
    buckets: dict[str, list[int]] = {}
    for i in range(n):
        gid = manual_member_to_gid.get(norm_keys[i])
        bkey = gid if gid else f"auto:{find(i)}"
        buckets.setdefault(bkey, []).append(i)

    def rank(idx: int):
        m = metas[idx]
        return (
            1 if m["exists"] and not m["temp"] else 0,
            1 if m["exists"] else 0,
            m["activity"] + (12 if m["gitRemote"] else 0) + (6 if m["manifest"] else 0),
            -len(norm_keys[idx]),
            float(groups[idx].get("seen") or 0),
        )

    cluster_info: dict[str, dict] = {}
    for bkey, members in buckets.items():
        primary_idx = max(members, key=rank)
        pm = metas[primary_idx]
        primary_key = groups[primary_idx]["key"]
        is_manual = bkey.startswith("custom:")
        if is_manual:
            spec = active_prefs["groups"][bkey]
            cluster_info[bkey] = {
                "id": bkey,
                "name": spec["name"],
                "primary": primary_key,
                "reason": "manual",
                "size": len(members),
                "manual": True,
                "color": spec.get("color", ""),
                "pinned": any(norm_keys[idx] in pinned_set for idx in members),
            }
        else:
            root_id = int(bkey.split(":", 1)[1])
            repo_tail = pm["gitRemote"].split("/")[-1] if pm["gitRemote"] else ""
            cname = pm["rawName"]
            if cname.lower() in GENERIC_NAMES and (repo_tail or pm["manifest"]):
                cname = repo_tail or pm["manifest"]
            if len(members) > 1 and pm["slug"] and pm["slug"] not in GENERIC_NAMES:
                if canonical_slug(cname) == pm["slug"] and cname.lower() != pm["slug"]:
                    cname = pm["slug"]
            cluster_info[bkey] = {
                "id": "cluster:" + primary_key,
                "name": cname,
                "primary": primary_key,
                "reason": reasons.get(root_id, "single") if len(members) > 1 else "single",
                "size": len(members),
                "manual": False,
                "color": "",
                "pinned": any(norm_keys[idx] in pinned_set for idx in members),
            }

    annotated: list[dict] = []
    for i, g in enumerate(groups):
        row = dict(g)
        m = metas[i]
        gid = manual_member_to_gid.get(norm_keys[i])
        bkey = gid if gid else f"auto:{find(i)}"
        row["cluster"] = dict(cluster_info[bkey])
        row["meta"] = {
            "category": m["category"],
            "bucketOverride": m["bucketOverride"],
            "ungrouped": norm_keys[i] in ungrouped_set,
            "exists": m["exists"],
            "gitRemote": m["gitRemote"],
            "manifest": m["manifest"],
            "stack": m["stack"],
            "slug": m["slug"],
        }
        annotated.append(row)

    return annotated


PROJECT_TEMPLATES = ("empty", "python", "web", "node", "skill")
_WINDOWS_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
_INVALID_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def default_parent_dir(current_folder: str | None = None) -> str:
    if current_folder:
        try:
            cur = Path(current_folder).resolve()
            parent = cur.parent
            if parent != cur and parent.is_dir() and not _is_temp_path(str(parent)):
                return str(parent)
        except OSError:
            pass
    if os.name == "nt":
        dev = Path("C:\\Dev")
        if dev.is_dir():
            return str(dev)
    return str(Path.home())


def _safe_pkg_name(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower()
    if not slug or slug[0].isdigit():
        slug = "app_" + slug if slug else "app"
    return slug


def _template_files(name: str, template: str) -> dict[str, str]:
    pkg = _safe_pkg_name(name)
    slug = canonical_slug(name) or pkg
    common_ignore = ".DS_Store\nThumbs.db\n.env\n.env.*\n*.log\n"
    if template == "python":
        return {
            "README.md": f"# {name}\n\nPython project created with Memdex Studio.\n\n## Run\n\n```bash\npython main.py\npython -m unittest discover -s tests\n```\n",
            ".gitignore": common_ignore + "__pycache__/\n*.py[cod]\n.venv/\ndist/\n*.egg-info/\n",
            "pyproject.toml": (
                f'[build-system]\nrequires = ["setuptools>=68"]\nbuild-backend = "setuptools.build_meta"\n\n'
                f'[project]\nname = "{slug}"\nversion = "0.1.0"\ndescription = "{name}"\nrequires-python = ">=3.10"\ndependencies = []\n'
            ),
            f"src/{pkg}/__init__.py": f'"""Core package for {name}."""\n\n__version__ = "0.1.0"\n\n\ndef greet(target: str = "{name}") -> str:\n    return f"Hello from {{target}}!"\n',
            "main.py": f'from pathlib import Path\nimport sys\n\nsys.path.insert(0, str(Path(__file__).resolve().parent / "src"))\nfrom {pkg} import greet\n\n\nif __name__ == "__main__":\n    print(greet())\n',
            "tests/test_main.py": f'from pathlib import Path\nimport sys\nimport unittest\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))\nfrom {pkg} import greet\n\n\nclass SmokeTests(unittest.TestCase):\n    def test_greet(self):\n        self.assertIn("{name}", greet())\n\n\nif __name__ == "__main__":\n    unittest.main()\n',
        }
    if template == "web":
        return {
            "README.md": f"# {name}\n\nWeb project created with Memdex Studio.\n",
            ".gitignore": common_ignore + "node_modules/\ndist/\n",
            "package.json": json.dumps({
                "name": slug, "version": "0.1.0", "private": True,
                "scripts": {"dev": "npx serve ."},
            }, indent=2) + "\n",
            "index.html": (
                f'<!doctype html>\n<html lang="ko">\n<head>\n  <meta charset="utf-8">\n'
                f'  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
                f'  <title>{name}</title>\n  <link rel="stylesheet" href="style.css">\n'
                f'  <script defer src="app.js"></script>\n</head>\n<body>\n'
                f'  <main class="shell">\n    <h1>{name}</h1>\n'
                f'    <p id="status">Ready in Memdex Studio.</p>\n    <button id="action" type="button">Run check</button>\n'
                f'  </main>\n</body>\n</html>\n'
            ),
            "style.css": (
                ":root { color-scheme: dark light; font-family: system-ui, sans-serif; }\n"
                "body { margin: 0; min-height: 100dvh; display: grid; place-items: center; }\n"
                ".shell { padding: 2rem; border-radius: 12px; border: 1px solid #8884; max-width: 560px; }\n"
            ),
            "app.js": (
                '"use strict";\n'
                'document.getElementById("action")?.addEventListener("click", () => {\n'
                f'  const el = document.getElementById("status");\n  if (el) el.textContent = "{name} is running (" + new Date().toLocaleTimeString() + ")";\n'
                "});\n"
            ),
        }
    if template == "node":
        return {
            "README.md": f"# {name}\n\nNode.js project created with Memdex Studio.\n\n```bash\nnode index.js\n```\n",
            ".gitignore": common_ignore + "node_modules/\ndist/\n",
            "package.json": json.dumps({
                "name": slug, "version": "0.1.0", "private": True, "type": "module",
                "main": "index.js", "scripts": {"start": "node index.js"},
            }, indent=2) + "\n",
            "index.js": f'console.log("Hello from {name}!");\n',
        }
    if template == "skill":
        return {
            "README.md": f"# {name}\n\nAgent Skill bundle created with Memdex Studio.\n",
            "SKILL.md": (
                f"---\nname: {slug}\n"
                f"description: Reusable agent skill for {name}. Describe when to trigger and expected output.\n---\n\n"
                f"# {name}\n\n## When to Use\n- Describe the exact user tasks or workflows this skill covers.\n\n"
                f"## Workflow\n1. Inspect context and constraints.\n2. Execute the verified procedure.\n3. Validate results before reporting.\n"
            ),
            "references/README.md": f"# References for {name}\n\nAdd checklists, rubrics, or API notes here.\n",
        }
    return {
        "README.md": f"# {name}\n\nCreated with Memdex Studio.\n",
        ".gitignore": common_ignore,
    }


def create_project(
    parent_dir: str,
    name: str,
    template: str = "empty",
    init_git: bool = True,
    db=None,
    init_memdex: bool = True,
) -> dict:
    """Create a new local project directory from a safe starter template."""
    if not isinstance(name, str):
        raise ValueError("Enter a project name.")
    clean = name.strip()
    if not clean or len(clean) > 64 or clean in (".", "..") or clean.startswith(".") or clean.endswith("."):
        raise ValueError("Enter a project name of 1 to 64 characters without leading or trailing dots.")
    if _INVALID_NAME_RE.search(clean) or clean.split(".")[0].lower() in _WINDOWS_RESERVED:
        raise ValueError("Project name contains invalid or reserved folder characters.")
    if template not in PROJECT_TEMPLATES:
        raise ValueError(f"Unknown template: {template}")
    if not isinstance(parent_dir, str) or not parent_dir.strip():
        raise ValueError("Choose a parent folder.")
    try:
        parent = Path(parent_dir).expanduser().resolve(strict=True)
    except OSError:
        raise ValueError("Parent folder does not exist.") from None
    if not parent.is_dir():
        raise ValueError("Parent path must be a folder.")

    target = parent / clean
    if target.exists():
        raise ValueError("A file or folder with that name already exists here.")

    target.mkdir(parents=False, exist_ok=False)
    for rel, content in _template_files(clean, template).items():
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="\n") as fh:  # write_text(newline=) is 3.10+
            fh.write(content)

    git_ok = False
    if init_git:
        try:
            r = subprocess.run(
                ["git", "init", "-q"],
                cwd=str(target),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            git_ok = r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            git_ok = False

    proj = projects.resolve(str(target))
    if init_memdex and db is not None:
        try:
            with closing(Store(str(db))) as store:
                store.index(proj)
                store.add_note(
                    proj,
                    "decision",
                    "Project initialized",
                    f"Created {clean} ({template} template) in Memdex Studio.",
                    author="studio-user",
                )
        except (sqlite3.Error, OSError):
            pass

    _META_CACHE.pop(_norm_path(str(target)), None)
    return {"folder": proj.root, "key": proj.key, "name": proj.name, "template": template, "git": git_ok}

