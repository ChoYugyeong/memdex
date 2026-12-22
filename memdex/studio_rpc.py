"""Electron's private stdio connection to the existing Memdex board."""
import argparse
import json
import os
import re
from pathlib import Path
import secrets
import sys

from . import project as projects, skills as skills_mod
from .board import read_db
from .board_web import read_endpoint, write_endpoint
from .desktop import _last_folder, _remember
from .store import Store, default_path
from .studio_chats import LocalChats
from . import studio_auto, studio_messages, studio_models, studio_participants, studio_projects, studio_variants, studio_workspace
from . import collaboration, studio_collaboration


def project_groups(path, current=None):
    """Aggregate recorded identities. No heuristics based on labels, senders or message text."""
    groups = {}

    def group(key):
        if key not in groups:
            groups[key] = dict(key=key, name=Path(key).name or key, messages=0, tasks=0,
                               seen=0, checkouts=[])
        return groups[key]

    with read_db(path) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} if db else set()
        for table, stamp in (("messages", "created_at"), ("tasks", "updated_at"), ("sessions", "last_seen_at"), ("notes", "created_at")):
            if table in tables:
                for key, count, seen in db.execute(
                    f"SELECT project,COUNT(*),MAX({stamp}) FROM {table} WHERE project NOT IN ('', '*') GROUP BY project"
                ):
                    row = group(key)
                    if table in ("messages", "tasks"):
                        row[table] = count
                    row["seen"] = max(row["seen"], seen or 0)
        if "chat_routes" in tables:
            for key, checkout, seen in db.execute(
                "SELECT project,checkout,MAX(last_seen_at) FROM chat_routes WHERE project <> '' "
                "GROUP BY project,checkout ORDER BY MAX(last_seen_at) DESC"
            ):
                row = group(key)
                if checkout:
                    row["checkouts"].append(checkout)
                row["seen"] = max(row["seen"], seen or 0)
    if current:
        row = group(current.key)
        if current.root:
            row["checkouts"].insert(0, current.root)
    for row in groups.values():
        roots = [row["key"], *row["checkouts"]]
        row["checkouts"] = list({os.path.normcase(p): p for p in roots}.values())
    return sorted(groups.values(), key=lambda row: (-row["seen"], row["key"]))


class Studio:
    def __init__(self, db, limit):
        self.db = db
        self.limit = limit
        self.settings = Path(default_path()).with_name("studio-project.txt")
        self.project = None
        self.live = False
        self.token = ""
        self.chats = LocalChats(memdex_db=db, cache=Path(db).with_name("studio-chats.json"))

    def select(self, project, live):
        self.project, self.live = project, live
        self.chats.cursors.clear()
        self.token = secrets.token_hex(24)
        if live:
            _remember(self.settings, project.root)
        return dict(token=self.token, key=project.key if project else "", name=project.name if project else "",
                    folder=project.root if live else None)

    def groups(self):
        rows = {r["key"]: r for r in project_groups(self.db, self.project)}
        for key, counts in self.chats.groups().items():
            row = rows.setdefault(key, dict(key=key, name=Path(key).name or key, messages=0, tasks=0,
                                            seen=0, checkouts=[key]))
            row.update(codex=counts["codex"], claude=counts["claude"],
                       antigravity=counts.get("antigravity", 0), gemini=counts.get("gemini", 0))
            row["seen"] = max(row["seen"], counts["seen"])
        return studio_projects.annotate_groups(
            sorted(rows.values(), key=lambda row: (-row["seen"], row["key"])),
            db=self.db,
        )

    def open_group(self, key, checkout=None):
        row = next((g for g in self.groups() if g["key"] == key), None)
        if not row or (checkout is not None and checkout not in row["checkouts"]):
            raise ValueError("Unknown project or checkout.")
        for folder in ([checkout] if checkout else row["checkouts"]):
            if Path(folder).is_absolute() and Path(folder).is_dir():
                project = projects.resolve(folder)
                if project.key == key:
                    return self.select(project, True)
        if checkout:
            raise ValueError("This checkout is unavailable or belongs to a different project.")
        return self.select(projects.Project("", key, row["name"], False), False)

    def dispatch(self, method, args):
        if method == "initial":
            folder = args.get("folder") or _last_folder(self.settings)
            if folder:
                return self.dispatch("folder", {"folder": folder})
            rows = self.groups()
            # With no folder remembered, open the project last worked in, not a chat app's one-off scratch
            # folder that happens to be newer.
            kept = [r for r in rows if (r.get("meta") or {}).get("category") != "temp"] or rows
            return self.open_group(kept[0]["key"]) if kept else self.select(None, False)
        if method == "folder":
            if not Path(args["folder"]).is_dir():
                raise ValueError("Project folder is unavailable.")
            return self.select(projects.resolve(args["folder"]), True)
        if method == "groups":
            return self.groups()
        if args.get("token") != self.token or not self.token:
            raise ValueError("This project view is closed.")
        if method == "defaultParent":
            return studio_projects.default_parent_dir(self.project.root if self.live and self.project else None)
        if method == "projectPrefs":
            return studio_projects.apply_pref_action(self.db, args.get("body") or {})
        if method == "createProject":
            created = studio_projects.create_project(
                parent_dir=args.get("parent", ""),
                name=args.get("name", ""),
                template=args.get("template", "empty"),
                init_git=bool(args.get("initGit", True)),
                db=self.db,
                init_memdex=bool(args.get("initMemdex", True)),
            )
            return self.select(projects.resolve(created["folder"]), True)
        if method == "select":
            return self.open_group(args["key"], args.get("checkout"))
        if method == "read":
            endpoint = args["endpoint"]
            if endpoint == "collaboration/modes":
                return collaboration.catalog()
            if endpoint.startswith("message/search?"):
                from itertools import islice
                from urllib.parse import unquote
                if not self.project:
                    return []
                query = unquote(endpoint.partition("?")[2]).strip()[:200]
                hits = studio_messages.search_chats(self.db, self.project, query)
                if query:
                    term = query.casefold()
                    native = (row for row in self.chats.listing(self.project.key)
                              if term in (row["source"] + " " + (row["title"] or "")).casefold())
                    hits.extend(dict(id=row["id"], title=row["title"] or row["source"], source=row["source"])
                                for row in islice(native, 8))
                return hits
            if self.project and endpoint == "organize/status":
                from . import organizer
                return organizer.read(self.db,self.project)
            if self.project and endpoint.startswith("memory/status"):
                from . import collector
                from urllib.parse import unquote
                return collector.status(self.db, self.project, unquote(endpoint.partition("?")[2]))
            if endpoint == "memory/models":
                from . import collector
                return collector.models()
            if self.live and endpoint == "message/files":
                return studio_workspace.files(self.project)
            if self.live and endpoint.startswith("model/connection/"):
                return studio_models.listing(self.db, self.project).get(endpoint[len("model/connection/"):])
            if self.live and endpoint == "model/qwen-code":
                return studio_models.qwen_choices()
            if self.live and endpoint == "model/gemini":
                return studio_models.gemini_choices()
            if self.live and endpoint == "model/antigravity":
                return studio_models.antigravity_choices()
            if self.live and endpoint == "model/gemini-catalog":
                return studio_models.gemini_catalog()
            if endpoint == "skills/list":
                with read_db(self.db) as db:
                    if not db or not db.execute("SELECT 1 FROM sqlite_master WHERE name='skills'").fetchone():
                        return []
                    has_app = db.execute("SELECT 1 FROM sqlite_master WHERE name='skill_approvals'").fetchone() is not None
                    app_sql = ("EXISTS(SELECT 1 FROM skill_approvals a WHERE a.name=s.name AND a.sha=s.sha)"
                               if has_app else "0")
                    return [dict(r) for r in db.execute(
                        f"SELECT s.id, s.name, s.agent, s.description, COALESCE(s.origin,'') AS origin, "
                        f"COALESCE(s.sha,'') AS sha, {app_sql} AS approved "
                        "FROM skills s ORDER BY approved DESC, s.name, s.agent LIMIT 2000"
                    )]
            if endpoint.startswith("skills/show/"):
                match = re.fullmatch(r"skills/show/([1-9][0-9]{0,12})", endpoint)
                if not match:
                    raise ValueError("Unknown skill.")
                sid = int(match[1])
                from contextlib import closing
                with closing(Store(str(self.db))) as store:
                    skills_mod.ensure(store.db)
                    row = store.db.execute("SELECT id, agent, name FROM skills WHERE id=?", (sid,)).fetchone()
                    if not row:
                        raise ValueError("Skill not found.")
                    got = skills_mod.show(store, row["name"], row["agent"], body_limit=8000)
                    if not got:
                        raise ValueError("Skill not found.")
                    info = dict(got["row"])
                    return {
                        "id": row["id"],
                        "name": info["name"],
                        "agent": info["agent"],
                        "description": info.get("description") or "",
                        "origin": info.get("origin") or "",
                        "sha": info.get("sha") or "",
                        "approved": bool(got["approved"]),
                        "hazards": got.get("hazards") or [],
                        "body": got["body"] if got["approved"] else "",
                        "truncated": bool(got.get("truncated")),
                    }
            if self.live and endpoint.startswith("model/options/"):
                return studio_variants.options(self.db,self.project,endpoint[len("model/options/"):])
            if endpoint == "message/recipients":
                if not self.live:
                    return []
                models = studio_models.listing(self.db, self.project)
                return studio_auto.directory(models) + [r for r in studio_messages.recipients(self.db, self.project)
                                                  if not studio_participants.model_id(r["id"])]
            project_key = self.project.key if self.project else ""
            if endpoint in ("ide/chats", "ide/refresh"):
                if endpoint == "ide/refresh":
                    self.chats.refresh(force=True)
                return self.chats.listing(project_key)
            if endpoint.startswith("ide/chat/"):
                match = re.fullmatch(r"ide/chat/((?:codex|claude|antigravity|gemini):[0-9a-fA-F-]{36})/([0-9]{1,15})", endpoint)
                if not match:
                    raise ValueError("Unknown chat.")
                return self.chats.page(project_key, match[1], int(match[2]))
            if not self.project and args["endpoint"] == "state":
                return dict(project="", tasks=[], sessions=[], messages=[], more=False)
            if not self.live and args["endpoint"] == "qa/options":
                return dict(files=[], skills=[])
            if self.project:
                result = read_endpoint(self.db, self.project, self.limit, endpoint)
                if endpoint == "state" or endpoint.startswith(("thread/", "history/")):
                    studio_auto.annotate(self.db, result["messages"])
                    studio_collaboration.annotate(self.db, result["messages"])
                    studio_messages.group_chats(self.db, self.project, result["messages"])
                    if endpoint == "state":
                        result["customModels"] = {k: v["name"] for k,v in studio_models.listing(self.db, self.project).items()}
                        result["modelTabs"] = studio_models.visible_tabs(self.db, self.project, result["customModels"])
                        result["chatModels"] = studio_variants.catalog(self.db,self.project)
                        result["participants"] = studio_participants.catalog(self.db, self.project)
                        result["projectKey"] = self.project.key
                        result["checkout"] = self.project.root if self.live else ""
                return result
        if method == "write" and self.project and str(args.get("action") or "").startswith("organize/"):
            from . import organizer
            action, body = args["action"], args["body"]
            if not isinstance(body,dict):
                raise ValueError("Invalid organization request.")
            if action in ("organize/preview","organize/apply"):
                studio_projects._META_CACHE.clear()
                self.chats.refresh(force=True)
                rows=self.groups()
                if action=="organize/preview":
                    return organizer.preview(self.db,self.project,rows)
                return organizer.apply(self.db,self.project,rows,body)
            if action=="organize/undo":
                return organizer.undo(self.db,self.project,body.get("change"))
            if action=="organize/advise":
                return organizer.advise(self.db,self.project,body)
            raise ValueError("Unknown organization action.")
        if method in ("terminalFolder", "write") and self.live:
            if not Path(self.project.root).is_dir() or projects.resolve(self.project.root).key != self.project.key:
                raise ValueError("The checkout changed. Reopen the project folder.")
            if method == "terminalFolder":
                return self.project.root
            if args["action"].startswith("memory/"):
                from . import collector
                if args["action"] == "memory/configure":
                    return collector.configure(self.db, self.project, args["body"])
                if args["action"] in ("memory/run", "memory/tick"):
                    return collector.start(self.db, self.project, due=args["action"] == "memory/tick")
                raise ValueError("Unknown memory action.")
            if args["action"] == "message":
                return studio_messages.send(self.db, self.project, args["body"])
            if args["action"] in ("collaboration/cancel", "collaboration/retry"):
                return studio_collaboration.control(self.db, self.project, args["body"], args["action"].split("/")[1])
            if args["action"] == "message/apply-file":
                return studio_workspace.apply(self.db, self.project, args["body"])
            if args["action"] == "model/select":
                return studio_variants.change(self.db,self.project,args["body"])
            if args["action"] == "model/add":
                return studio_models.register(self.db, self.project, args["body"])
            if args["action"] == "model/update":
                return studio_models.update_custom(self.db, self.project, args["body"])
            if args["action"] == "model/remove":
                return studio_models.remove_custom(self.db, self.project, args["body"])
            if args["action"] == "skills/scan":
                from contextlib import closing
                with closing(Store(str(self.db))) as store:
                    return skills_mod.refresh(store, "studio", project_root=self.project.root)
            if args["action"] == "model/tab":
                return studio_models.set_tab(self.db, self.project, args["body"])
            if args["action"] == "message/participants":
                return studio_participants.change(self.db, self.project, args["body"])
            if args["action"] == "message/retry":
                return studio_auto.retry(self.db, self.project, args["body"])
            return write_endpoint(self.db, self.project, args["action"], args["body"])
        raise ValueError("Open a local project folder to use this action.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=default_path())
    parser.add_argument("--limit", type=int, default=25, choices=range(1, 101))
    opts = parser.parse_args()
    studio = Studio(opts.db, opts.limit)
    for line in sys.stdin.buffer:
        rid = None
        try:
            request = json.loads(line)
            rid = request["id"]
            result = studio.dispatch(request["method"], request["args"])
            reply = {"id": rid, "value": result}
        except Exception as exc:
            reply = {"id": rid, "error": str(exc)}
        print(json.dumps(reply, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
