"""Conversation model choices and the immutable choices used for individual sends."""
import json
import os
import time
from contextlib import closing
from pathlib import Path

from . import review_providers, studio_credentials, studio_models, studio_participants as participants
from .board import read_db
from .store import STUDIO_OPERATOR, Store


def _exists(db, table):
    return db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def catalog(path, project):
    result = {}
    with read_db(path) as db:
        if _exists(db, "studio_chat_models"):
            for root, ai, model in db.execute("SELECT root,ai,model FROM studio_chat_models WHERE project=?", (project.key,)):
                result.setdefault(root, {})[ai] = model
    return result


def _current(db, project, root):
    if not _exists(db, "studio_chat_models"):
        return {}
    return dict(db.execute("SELECT ai,model FROM studio_chat_models WHERE project=? AND root=?", (project,root)))


def _save(db, project, root, ai, model):
    db.execute("""CREATE TABLE IF NOT EXISTS studio_chat_models (project TEXT NOT NULL,root INTEGER NOT NULL,
               ai TEXT NOT NULL,model TEXT NOT NULL,PRIMARY KEY(project,root,ai))""")
    if model:
        db.execute("INSERT INTO studio_chat_models VALUES(?,?,?,?) ON CONFLICT(project,root,ai) DO UPDATE SET model=excluded.model",
                   (project,root,ai,model))
    else:
        db.execute("DELETE FROM studio_chat_models WHERE project=? AND root=? AND ai=?", (project,root,ai))


def change(path, project, body):
    if not isinstance(body,dict) or type(body.get("root")) is not int or not participants.model_id(body.get("ai")):
        raise ValueError("Choose a participant in a Studio chat.")
    ai, root = body["ai"], body["root"]
    model = body.get("model")
    if model != "" and not studio_models.valid_model(model):
        raise ValueError("Invalid model ID.")
    with closing(Store(str(path))) as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM messages WHERE project=? AND id=? AND reply_to IS NULL", (project.key,root)).fetchone()
        if not row or row["sender"] != STUDIO_OPERATOR or ai not in participants.current(db,row):
            raise ValueError("The participant list changed. Reopen the model picker.")
        old = _current(db,project.key,root).get(ai,"")
        if old not in (model,body.get("expected")):
            raise ValueError("The model changed in another window. Reopen the model picker.")
        _save(db,project.key,root,ai,model)
        return _current(db,project.key,root)


def snapshot(db, project, root, mid, members, requested):
    if requested is not None and (not isinstance(requested,dict) or
            any(ai not in members or not studio_models.valid_model(m) for ai,m in requested.items())):
        raise ValueError("Invalid model selection.")
    chosen = requested or {}
    if root != mid:
        chosen = {ai:m for ai,m in _current(db,project,root).items() if ai in members}
        if requested is not None and chosen != requested:
            raise ValueError("The model changed in another window. Check the selection and send again.")
    if chosen:
        db.execute("""CREATE TABLE IF NOT EXISTS studio_request_models (request INTEGER NOT NULL,
                   ai TEXT NOT NULL,model TEXT NOT NULL,PRIMARY KEY(request,ai))""")
        for ai, model in chosen.items():
            if root == mid:
                _save(db,project,root,ai,model)
            db.execute("INSERT INTO studio_request_models VALUES(?,?,?)", (mid,ai,model))


def requested_model(db, mid, ai):
    if _exists(db, "studio_request_models"):
        row = db.execute("SELECT model FROM studio_request_models WHERE request=? AND ai=?", (mid,ai)).fetchone()
        if row:
            return row[0]
    return None


def _ollama_chat_models():
    models = review_providers.local_json("/api/tags", timeout=3)["models"]
    choices = []
    deadline = time.monotonic() + 4
    for row in models:
        model = row.get("name")
        if not studio_models.valid_model(model):
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        details = review_providers.local_json("/api/show", {"model": model}, timeout=min(remaining, 2))
        # Older Ollama servers omit capabilities. Newer servers identify embedding-only models.
        if "capabilities" not in details or "completion" in details["capabilities"]:
            choices.append(model)
    return choices


def options(path, project, ai):
    if ai in studio_models.MODELS:
        provider = ai[6:]
        default = {"codex":"", "claude":"sonnet"}.get(provider, studio_models.MODELS[ai])
        config = {}
    else:
        config = studio_models.listing(path,project).get(ai)
        if not config:
            raise ValueError("Unknown project model.")
        provider, default = config["provider"], config["model"]
    choices, unavailable = [], False
    labels = {}
    try:
        if provider == "codex":
            home = Path(os.getenv("CODEX_HOME") or Path.home()/".codex")
            models = json.loads((home/"models_cache.json").read_text(encoding="utf-8"))["models"]
            choices = [m.get("slug") for m in models if m.get("visibility") == "list"]
        elif provider == "claude":
            choices = ["sonnet","opus","haiku"]
        elif provider == "deepseek":
            choices = ["deepseek-flash", studio_models.DEEPSEEK_PRO]
        elif provider == "antigravity":
            choices = list(studio_models.antigravity_choices())
            labels = {m: f"{name} · Antigravity" for m, name in studio_models.antigravity_choices().items()}
        elif provider == "antigravity-api":
            choices = list(studio_models.ANTIGRAVITY_MODELS)
            labels = {m: f"{name} · Antigravity Agent" for m, name in studio_models.ANTIGRAVITY_MODELS.items()}
        elif provider in studio_models.API_PROVIDERS:
            with read_db(path) as db:
                connection = studio_credentials.for_request(db, project.key, config)
            try:
                choices = studio_models.compatible_choices(connection)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                if provider == "gemini-api":
                    choices = list(studio_models.GEMINI_MODELS)
                else:
                    raise
            if provider == "gemini-api":
                labels = {m: studio_models.GEMINI_MODELS.get(m, m) for m in choices if studio_models.valid_model(m)}
        elif provider == "qwen-code":
            choices = list(studio_models.qwen_choices())
        elif provider == "gemini":
            cli_models = {}
            try:
                cli_models = studio_models.gemini_choices()
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
            ag_models = {studio_models.ANTIGRAVITY_PREFIX + k: f"{name} · Antigravity"
                         for k, name in studio_models.ANTIGRAVITY_MODELS.items()}
            api_models = {studio_models.GEMINI_API_PREFIX + k: f"{name} · Gemini API"
                          for k, name in studio_models.GEMINI_MODELS.items()}
            choices = [*cli_models, *ag_models, *api_models]
            labels = {**{k: f"{name} · Gemini CLI" for k, name in cli_models.items()}, **ag_models, **api_models}
        else:
            choices = _ollama_chat_models()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        unavailable = True
    if provider == "qwen":
        labels = {m: m+" · Ollama" for m in choices if studio_models.valid_model(m)}
        try:
            cloud = {studio_models.QWEN_CODE_PREFIX+k: name+" · Qwen Code" for k,name in studio_models.qwen_choices().items()}
            choices = [*cloud, *choices]
            labels.update(cloud)
            if cloud:
                unavailable = False
        except (OSError, ValueError):
            pass
    result = dict(default=default, provider=provider, unavailable=unavailable,
                  choices=list(dict.fromkeys(m for m in choices if studio_models.valid_model(m)))[:200])
    if labels:
        result["labels"] = {m:labels[m] for m in result["choices"] if m in labels}
    return result
