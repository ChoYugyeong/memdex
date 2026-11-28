"""Project model registrations and additional chat transports for the desktop Studio."""
from contextlib import closing
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .assigned_wake import child_env
from . import studio_credentials
from .board import read_db
from .review_providers import answer
from .store import Store

MODELS = {"model:claude": "Sonnet", "model:codex": "Codex", "model:qwen": "qwen2.5:latest",
          "model:deepseek": "deepseek-flash", "model:gemini": "auto", "model:antigravity": "gemini-4-neon"}
DEEPSEEK_PRO = "deepseek-v4-pro"
# Built-in Qwen shares a picker across two transports. Existing Ollama IDs stay literal.
QWEN_CODE_PREFIX = "qwen-code/"
# Built-in Gemini shares a picker across Gemini CLI, Antigravity (CLI / Managed Agent), and Gemini API.
ANTIGRAVITY_PREFIX = "antigravity/"
GEMINI_API_PREFIX = "gemini-api/"
ANTIGRAVITY_AGENT = "antigravity-preview-09-2026"
GEMINI_INTERACTIONS_BASE = "https://generativelanguage.googleapis.com/v1"
GEMINI_INTERACTIONS_BETA_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODELS = {
    "gemini-4-neon": "Gemini 4 Neon",
    "gemini-4-neon:high": "Gemini 4 Neon (High)",
    "gemini-4-neon:low": "Gemini 4 Neon (Low)",
    "gemini-4-carbon": "Gemini 4 Carbon",
    "gemini-4-argon": "Gemini 4 Argon",
    "gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-3.6-flash": "Gemini 3.6 Flash",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
    "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
    "gemma-4-31b-it": "Gemma 4 31B IT",
    "gemma-4-26b-a4b-it": "Gemma 4 26B-A4B IT",
}
ANTIGRAVITY_MODELS = {
    "gemini-4-neon": "Gemini 4 Neon",
    "gemini-4-neon:high": "Gemini 4 Neon (High)",
    "gemini-4-neon:low": "Gemini 4 Neon (Low)",
    "gemini-4-carbon": "Gemini 4 Carbon",
    "gemini-4-argon": "Gemini 4 Argon",
    "gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-3.6-flash": "Gemini 3.6 Flash",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
}
_ANTIGRAVITY_CLI_DISPLAY = {
    "gemini-4-neon": "gemini-4-neon-medium",
    "gemini-4-neon:high": "Gemini 4 Neon (High)",
    "gemini-4-neon:low": "Gemini 4 Neon (Low)",
}
_THINKING_LEVELS = ("minimal", "low", "medium", "high")
_DEPRECATED_GEMINI_PREFIXES = ("gemini-2.5-", "gemini-2.0-", "gemini-1.5-", "gemini-1.0-")
API_PROVIDERS = ("compatible", "openai-api", "claude-api", "gemini-api", "antigravity-api", "qwen-api", "deepseek-api")
PROVIDERS = ("ollama", "codex", "claude", "deepseek", "qwen-code", "gemini", "antigravity", *API_PROVIDERS)


def custom_id(value):
    return isinstance(value, str) and re.fullmatch(r"model:custom-[0-9a-f]{20}", value) is not None


def entries(db, project_key):
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='studio_custom_models'").fetchone():
        return {}
    return {row["address"]: dict(row) for row in db.execute(
        "SELECT address,name,provider,model,base FROM studio_custom_models WHERE project=? ORDER BY name,address",
        (project_key,))}


def listing(path, project):
    with read_db(path) as db:
        return entries(db, project.key)


def visible_tabs(path, project, custom):
    tabs = dict.fromkeys(("model:qwen", "model:gemini", "model:antigravity", "model:deepseek", *custom))
    with read_db(path) as db:
        if db and db.execute("SELECT 1 FROM sqlite_master WHERE name='studio_model_tabs'").fetchone():
            for ai, visible in db.execute("SELECT ai,visible FROM studio_model_tabs WHERE project=? ORDER BY rowid", (project.key,)):
                if visible and (ai in MODELS or ai in custom):
                    tabs[ai] = None
                else:
                    tabs.pop(ai, None)
    return list(tabs)


def set_tab(path, project, body):
    if not isinstance(body, dict) or type(body.get("visible")) is not bool or not isinstance(body.get("ai"), str):
        raise ValueError("Choose a project model.")
    ai = body["ai"]
    with closing(Store(str(path))) as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        if ai not in MODELS and ai not in entries(db, project.key):
            raise ValueError("Unknown project model.")
        db.execute("""CREATE TABLE IF NOT EXISTS studio_model_tabs (
            project TEXT NOT NULL, ai TEXT NOT NULL, visible INTEGER NOT NULL, PRIMARY KEY(project,ai))""")
        db.execute("INSERT INTO studio_model_tabs VALUES(?,?,?) ON CONFLICT(project,ai) DO UPDATE SET visible=excluded.visible",
                   (project.key, ai, body["visible"]))
    return visible_tabs(path, project, listing(path, project))


def qwen_command():
    binary = shutil.which("qwen.exe" if os.name == "nt" else "qwen")
    if not binary and os.name == "nt":
        candidate = Path.home() / ".qwen/bin/qwen/qwen.exe"
        if candidate.is_file():
            binary = str(candidate)
    if not binary:
        raise ValueError("Qwen Code CLI is unavailable.")
    return binary


def gemini_command():
    binary = shutil.which("gemini")
    if binary and not binary.lower().endswith((".cmd", ".bat", ".ps1")):
        return [binary]
    node = shutil.which("node")
    if binary and node:
        package = Path(binary).parent / "node_modules/@google/gemini-cli"
        manifest = package / "package.json"
        if manifest.is_file():
            entry = (package / json.loads(manifest.read_text(encoding="utf-8"))["bin"]["gemini"]).resolve()
            if entry.is_relative_to(package.resolve()) and entry.is_file():
                return [node, str(entry)]
    raise ValueError("Gemini CLI is unavailable.")


def cli_catalog(command, provider):
    with tempfile.TemporaryDirectory(prefix="memdex-model-list-") as root:
        try:
            result = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL,
                                    encoding="utf-8", errors="replace", capture_output=True, timeout=10,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ValueError(f"{provider} model discovery timed out.") from None
    if result.returncode:
        raise ValueError(f"Could not list {provider} models.")
    return result.stdout


def gemini_choices():
    rows = json.loads(cli_catalog([*gemini_command(), "models", "list", "-o", "json"], "Gemini CLI"))
    if not isinstance(rows, list):
        raise ValueError("Unexpected Gemini model catalog.")
    return {row["modelId"]: row.get("displayName") or row["modelId"] for row in rows
            if isinstance(row, dict) and valid_model(row.get("modelId"))}


def qwen_choices():
    output = cli_catalog([qwen_command(), "--list-models"], "Qwen Code")
    models = {}
    for line in output.splitlines():
        match = re.fullmatch(r"(.+?)\s+\(([^()]+)\)", line.strip())
        if match and valid_model(match[2]):
            models[match[2]] = match[1]
    return models


def antigravity_command():
    override = (os.environ.get("MEMDEX_ANTIGRAVITY_BIN") or "").strip()
    if override and Path(override).is_file():
        return [override]
    binary = shutil.which("agy") or (shutil.which("agy.exe") if os.name == "nt" else None)
    if binary and not binary.lower().endswith((".cmd", ".bat", ".ps1")):
        return [binary]
    if binary and os.name == "nt":
        node = shutil.which("node")
        for pkg in ("@google/antigravity-cli", "@google/agy", "antigravity-cli"):
            package = Path(binary).parent / "node_modules" / pkg
            manifest = package / "package.json"
            if node and manifest.is_file():
                try:
                    bins = json.loads(manifest.read_text(encoding="utf-8")).get("bin")
                    rel = bins.get("agy") if isinstance(bins, dict) else bins
                    if isinstance(rel, str):
                        entry = (package / rel).resolve()
                        if entry.is_relative_to(package.resolve()) and entry.is_file():
                            return [node, str(entry)]
                except (OSError, ValueError, KeyError, TypeError):
                    pass
        if binary.lower().endswith((".cmd", ".bat")):
            return [os.environ.get("COMSPEC", "cmd.exe"), "/c", binary]
    raise ValueError("Antigravity CLI (agy) is unavailable.")


def antigravity_choices():
    return dict(ANTIGRAVITY_MODELS)


def gemini_catalog():
    return dict(GEMINI_MODELS)


def gemini_api_key(config=None):
    if isinstance(config, dict) and config.get("api_key"):
        return config["api_key"]
    base = config.get("base", "") if isinstance(config, dict) else ""
    if base:
        try:
            auth = _api_headers(base).get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:]
        except ValueError:
            pass
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        value = (os.environ.get(name) or "").strip()
        if value and value.isascii() and value.isprintable():
            return value
    return ""


def _extract_interactions_text(event):
    """Extract final model text from a Gemini Interactions API response (steps schema or legacy outputs)."""
    if not isinstance(event, dict):
        return ""
    if isinstance(event.get("output_text"), str) and event["output_text"].strip():
        return event["output_text"]
    steps = event.get("steps")
    if isinstance(steps, list):
        trailing = []
        for step in reversed(steps):
            if not isinstance(step, dict):
                continue
            if step.get("type") == "model_output":
                parts = [p["text"] for p in (step.get("content") or [])
                         if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)]
                if parts:
                    trailing.append("\n".join(parts))
            elif trailing:
                break
        if trailing:
            return "\n".join(reversed(trailing))
    outputs = event.get("outputs")
    if isinstance(outputs, list):
        parts = [item["text"] for item in outputs
                 if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str)]
        if parts:
            return "\n".join(parts)
    return ""


def _is_native_gemini_base(base):
    return not base.rstrip("/").endswith("/openai")


def _split_thinking(model):
    """Split optional `:high` / `:medium` / `:low` / `:minimal` thinking-level suffix from a Gemini model ID."""
    text = (model or "gemini-4-neon").strip()
    if ":" in text:
        base, suffix = text.rsplit(":", 1)
        if suffix.lower() in _THINKING_LEVELS and base:
            return base, suffix.lower()
    return text, ""


def run_gemini_interactions(config, payload, system, timeout):
    provider = config.get("provider", "gemini-api")
    is_agent = provider == "antigravity-api"
    default_base = GEMINI_INTERACTIONS_BETA_BASE if is_agent else GEMINI_INTERACTIONS_BASE
    base = base_url(config.get("base") or default_base)
    key = gemini_api_key(config)
    if not key:
        if is_agent:
            return "failed", "Antigravity Agent API requires GEMINI_API_KEY or a saved Studio API key."
        return "failed", "Gemini API requires GEMINI_API_KEY or a saved Studio API key."
    model, thinking_level = _split_thinking(config.get("model") or "gemini-4-neon")
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    if is_agent:
        endpoint = "/interactions"
        if base.rstrip("/").endswith("/v1"):
            base = base.rstrip("/")[:-3] + "/v1beta"
        data = {
            "agent": ANTIGRAVITY_AGENT,
            "input": payload,
            "system_instruction": system,
            "environment": "remote",
        }
        if model and model != ANTIGRAVITY_AGENT:
            data["agent_config"] = {"type": "antigravity", "model": model}
    else:
        endpoint = "/interactions"
        data = {
            "model": model,
            "input": payload,
            "system_instruction": system,
            "store": False,
        }
        if thinking_level:
            data["generation_config"] = {"thinking_level": thinking_level}
    req = Request(base + endpoint, data=json.dumps(data).encode("utf-8"), headers=headers)
    try:
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            return "failed", "The response exceeded the size limit."
        event = json.loads(raw)
        status = event.get("status") if isinstance(event, dict) else None
        if status in ("failed", "cancelled"):
            err = event.get("error")
            detail = err.get("message") if isinstance(err, dict) else (str(err) if err else status)
            return "failed", f"Gemini Interactions API failed: {detail}"
        text = _extract_interactions_text(event)
        return answer(text, status == "incomplete")
    except HTTPError as exc:
        if exc.code in (401, 403):
            return "failed", f"Gemini API returned HTTP {exc.code}. Check your GEMINI_API_KEY permissions."
        if exc.code == 429:
            return "failed", "Gemini API rate limit or quota reached (HTTP 429). Retry shortly."
        return "failed", f"Gemini API returned HTTP {exc.code}. Check the base URL, model ID and credentials."
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return "failed", "Could not read a reply from Gemini Interactions API."


def _antigravity_reply(proc):
    final = {}
    attempted_tool = None
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("event") == "result" and isinstance(event.get("result"), dict):
            final = event["result"]
        step = event.get("step_update")
        if isinstance(step, dict) and step.get("step_type") == "tool":
            name = step.get("tool_name")
            attempted_tool = name if isinstance(name, str) and re.fullmatch(r"[\w.-]{1,120}", name) else ""

    # Print mode can exit zero after a tool was denied. Never inspect the answer
    # itself for error words: reviewing permission failures is a legitimate task.
    detail = (proc.stderr or "") + "\n" + str(final.get("error", ""))
    tool = f" ({attempted_tool})" if attempted_tool else ""
    if re.search(r"auto[- ]denied|tool[^\n]*(?:denied|approval required)|"
                 r"(?:require[sd]?|needs?) (?:user )?(?:approval|permission)|headless mode cannot prompt", detail, re.I):
        return "failed", (f"Antigravity needed tool approval{tool} in an unattended run. "
                          "Include the required evidence in the request.")
    if attempted_tool is not None:
        return "failed", (f"Antigravity attempted a tool{tool} during a text-only request. "
                          "Include the required evidence in the request.")
    if final.get("status") == "WAITING":
        return "failed", "Antigravity stopped while waiting for input in an unattended run."
    if proc.returncode == 0 and final.get("status") == "SUCCESS" and not final.get("error"):
        return answer(final.get("response"))
    if re.search(r"rate.?limit|quota|429|resource.?exhausted", detail, re.I):
        return "failed", "Antigravity usage limit reached. Check account quota and retry."
    if re.search(r"login|auth|credential", detail, re.I):
        return "failed", "Antigravity CLI is not signed in. Run `agy` once to sign in."
    return "failed", "Antigravity CLI did not return a successful final answer. Check the selected model and CLI diagnostics."


def run_antigravity(root, payload, model, system, timeout, *, api_key=None):
    chosen = (model or "gemini-4-neon").strip()
    if chosen.startswith(ANTIGRAVITY_PREFIX):
        chosen = chosen[len(ANTIGRAVITY_PREFIX):]
    cli_model = _ANTIGRAVITY_CLI_DISPLAY.get(chosen, chosen)
    try:
        base_cmd = antigravity_command()
    except ValueError:
        base_cmd = None
    if base_cmd:
        prompt = (system + "\nUse only the supplied text. Do not call tools, including memdex, or write files. "
                  "Return your answer here. Memdex handles delivery.\n\n" + payload)
        command = [*base_cmd, "--sandbox", "--disable-slash-commands", "--settings",
                   '{"toolPermission":"strict"}', "--input-format", "stream-json", "--output-format", "stream-json"]
        if cli_model and cli_model not in ("auto", ANTIGRAVITY_AGENT):
            command.extend(["--model", cli_model])
        try:
            result = subprocess.run(command, cwd=root, env=child_env("studio-antigravity", root),
                                    input=json.dumps({"event": "user", "message": {"content": prompt}}) + "\n",
                                    encoding="utf-8", errors="replace",
                                    capture_output=True, timeout=timeout,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return _antigravity_reply(result)
        except subprocess.TimeoutExpired:
            return "failed", "Antigravity CLI timed out."
        except OSError:
            pass
    key = api_key or gemini_api_key()
    if key:
        return run_gemini_interactions(
            {"provider": "antigravity-api", "base": GEMINI_INTERACTIONS_BETA_BASE,
             "model": chosen, "api_key": key},
            payload, system, timeout,
        )
    if not base_cmd:
        return ("failed",
                "Antigravity CLI (`agy`) was not found and GEMINI_API_KEY is not set. "
                "Install/sign in to Antigravity CLI, set GEMINI_API_KEY, or click Connect with API key.")
    return "failed", "Antigravity CLI could not answer. Check `agy` login, selected Gemini model and usage limits."


def run_gemini(root, payload, model, system, timeout):
    if isinstance(model, str) and model.startswith(ANTIGRAVITY_PREFIX):
        return run_antigravity(root, payload, model[len(ANTIGRAVITY_PREFIX):], system, timeout)
    if isinstance(model, str) and model.startswith(GEMINI_API_PREFIX):
        return run_gemini_interactions(
            {"provider": "gemini-api", "base": GEMINI_INTERACTIONS_BASE,
             "model": model[len(GEMINI_API_PREFIX):]},
            payload, system, timeout,
        )
    policy = Path(root) / "studio-chat.toml"
    policy.write_text('[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n', encoding="utf-8")
    command = [*gemini_command(), "--model", model, "--policy", str(policy), "--extensions", "none",
               "--allowed-mcp-server-names", "studio-no-servers", "--output-format", "json", "--prompt", system]
    try:
        result = subprocess.run(command, cwd=root, env=child_env("studio-gemini", root), input=payload,
                                encoding="utf-8", errors="replace", capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode == 0:
            event = json.loads(result.stdout)
            if isinstance(event, dict) and not event.get("error"):
                return answer(event.get("response"))
        if "UNSUPPORTED_CLIENT" in result.stderr or "no longer supported for Gemini Code Assist" in result.stderr:
            return ("failed",
                    "UNSUPPORTED_CLIENT: Gemini Code Assist rejected this CLI for the signed-in account. "
                    "Switch to an Antigravity or Gemini API model in Model details.")
    except subprocess.TimeoutExpired:
        return "failed", "Gemini CLI timed out."
    except (ValueError, OSError):
        pass
    return "failed", "Gemini CLI could not answer. Check the CLI login, selected model and usage limits."


def run_qwen_code(root, payload, model, system, timeout):
    command = [qwen_command(), "--model", model, "--tools", "", "--strict-mcp-config",
               "--no-session-persistence", "--system-prompt", system, "--print", "--output-format", "json"]
    try:
        result = subprocess.run(command, cwd=root, env=child_env("studio-qwen", root), input=payload,
                                encoding="utf-8", errors="replace", capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode == 0:
            # Some CLI installations print skill-name notices before the JSON result.
            lines = result.stdout.strip().splitlines()
            first = next((i for i,line in enumerate(lines) if line.lstrip().startswith(("{", "["))), len(lines))
            events = json.loads("\n".join(lines[first:]))
            for event in reversed(events if isinstance(events, list) else [events]):
                if isinstance(event, dict) and event.get("type") == "result" and not event.get("is_error"):
                    return answer(event.get("result"))
    except subprocess.TimeoutExpired:
        return "failed", "Qwen Code timed out."
    except (ValueError, OSError):
        pass
    return "failed", "Qwen Code could not answer. Check the CLI login, selected model and usage limits."


def base_url(raw):
    if not isinstance(raw, str) or len(raw) > 1024:
        raise ValueError("Enter a valid API base URL.")
    raw = raw.strip().rstrip("/")
    uri = urlsplit(raw)
    try:
        local = uri.hostname == "localhost" or ipaddress.ip_address(uri.hostname or "").is_loopback
    except ValueError:
        local = False
    if (not uri.hostname or uri.username is not None or uri.password is not None or uri.query or uri.fragment
            or re.search(r"[\s\\\x00-\x1f]", raw) or (uri.scheme != "https" and not (uri.scheme == "http" and local))):
        raise ValueError("Use an HTTPS base URL, or HTTP on localhost, without credentials, query or fragment.")
    _ = uri.port  # Reject malformed ports before saving.
    return raw


def valid_model(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,159}", value) is not None


def register(path, project, body):
    if not isinstance(body, dict) or body.get("provider") not in PROVIDERS:
        raise ValueError("Choose a supported connection.")
    provider = body["provider"]
    name, model = body.get("name"), body.get("model")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or not name.isprintable():
        raise ValueError("Enter a display name of 1 to 48 characters.")
    name = name.strip()
    if not isinstance(model, str) or not valid_model(model.strip()):
        raise ValueError("Enter a model ID without spaces, such as qwen2.5:latest.")
    model = model.strip()
    base = base_url(body.get("base")) if provider in API_PROVIDERS else ""
    key = body.get("apiKey", "")
    if key and provider not in API_PROVIDERS:
        raise ValueError("Choose an API connection for this key.")
    if "model:" + name.casefold() in MODELS:
        raise ValueError("This display name already exists.")
    config = [name, provider, model, base]
    address = "model:custom-" + hashlib.sha256(json.dumps(config).encode()).hexdigest()[:20]
    with closing(Store(str(path))) as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS studio_custom_models (
            project TEXT NOT NULL,address TEXT NOT NULL, name TEXT NOT NULL,name_key TEXT NOT NULL,
            provider TEXT NOT NULL,model TEXT NOT NULL,base TEXT NOT NULL,
            PRIMARY KEY(project,address), UNIQUE(project,name_key))""")
        existing = db.execute("SELECT address FROM studio_custom_models WHERE project=? AND name_key=?",
                              (project.key, name.casefold())).fetchone()
        if existing and existing[0] != address:
            raise ValueError("This display name already exists.")
        if not existing and provider in API_PROVIDERS and provider != "compatible" and not key:
            raise ValueError("Enter an API key for this provider.")
        if not existing:
            db.execute("INSERT INTO studio_custom_models VALUES(?,?,?,?,?,?,?)",
                       (project.key, address, name, name.casefold(), provider, model, base))
        if key:
            studio_credentials.save(db, project.key, address, base, key)
    return dict(id=address, name=name)


def update_custom(path, project, body):
    if not isinstance(body, dict) or not custom_id(body.get("id")):
        raise ValueError("Choose a custom project model to edit.")
    address = body["id"]
    with closing(Store(str(path))) as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        current = entries(db, project.key).get(address)
        if not current:
            raise ValueError("This custom model is not registered in this project.")
        provider = current["provider"]
        name = body.get("name", current["name"])
        model = body.get("model", current["model"])
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or not name.isprintable():
            raise ValueError("Enter a display name of 1 to 48 characters.")
        name = name.strip()
        if "model:" + name.casefold() in MODELS:
            raise ValueError("This display name already exists.")
        if not isinstance(model, str) or not valid_model(model.strip()):
            raise ValueError("Enter a model ID without spaces, such as qwen2.5:latest.")
        model = model.strip()
        base = base_url(body.get("base", current["base"])) if provider in API_PROVIDERS else ""
        key = body.get("apiKey", "")
        if key and provider not in API_PROVIDERS:
            raise ValueError("Choose an API connection for this key.")
        clash = db.execute("SELECT address FROM studio_custom_models WHERE project=? AND name_key=? AND address<>?",
                           (project.key, name.casefold(), address)).fetchone()
        if clash:
            raise ValueError("This display name already exists.")
        if base != current["base"] and provider in API_PROVIDERS and not key:
            # Re-bind existing encrypted credential to the new base URL if present.
            try:
                old_cfg = studio_credentials.for_request(db, project.key, current)
                if old_cfg.get("api_key"):
                    key = old_cfg["api_key"]
            except ValueError:
                pass
        db.execute("UPDATE studio_custom_models SET name=?, name_key=?, model=?, base=? WHERE project=? AND address=?",
                   (name, name.casefold(), model, base, project.key, address))
        if key:
            studio_credentials.save(db, project.key, address, base, key)
    return dict(id=address, name=name, provider=provider, model=model, base=base)


def remove_custom(path, project, body):
    if not isinstance(body, dict) or not custom_id(body.get("id")):
        raise ValueError("Choose a custom project model to remove.")
    address = body["id"]
    with closing(Store(str(path))) as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        if address not in entries(db, project.key):
            raise ValueError("This custom model is not registered in this project.")
        db.execute("DELETE FROM studio_custom_models WHERE project=? AND address=?", (project.key, address))
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='studio_model_tabs'").fetchone():
            db.execute("DELETE FROM studio_model_tabs WHERE project=? AND ai=?", (project.key, address))
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='studio_credentials'").fetchone():
            db.execute("DELETE FROM studio_credentials WHERE project=? AND address=?", (project.key, address))
    return dict(id=address, removed=True)


def codex_command():
    binary = shutil.which("codex")
    if binary and not binary.lower().endswith((".cmd", ".bat", ".ps1")):
        return [binary]
    if binary:
        entry = Path(binary).parent / "node_modules/@openai/codex/bin/codex.js"
        if entry.is_file() and os.name == "nt":
            arch = os.environ.get("PROCESSOR_ARCHITECTURE", "").upper()
            platform = {"AMD64": ("x64", "x86_64"), "ARM64": ("arm64", "aarch64")}.get(arch)
            if platform:
                package, target = platform
                vendor = entry.parents[1] / f"node_modules/@openai/codex-win32-{package}/vendor/{target}-pc-windows-msvc"
                for native in (vendor / "bin/codex.exe", vendor / "codex/codex.exe"):
                    if native.is_file():
                        return [str(native)]
        node = shutil.which("node")
        if entry.is_file() and node:
            return [node, str(entry)]
    native = shutil.which("codex.exe")
    if native:
        return [native]
    raise ValueError("Codex CLI is unavailable. Install Codex CLI and sign in with codex login.")


def run_codex(root, payload, model, system, timeout):
    output = Path(root) / "reply.txt"
    command = codex_command() + ["exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                                 "--sandbox", "read-only", "-c", 'web_search="disabled"',
                                 "-c", "project_doc_max_bytes=0"]
    for feature in ("apps", "plugins", "hooks", "shell_tool", "unified_exec"):
        command.extend(["--disable", feature])
    if model:
        command.extend(["--model", model])
    try:
        result = subprocess.run(command + ["--output-last-message", str(output), "-"], cwd=root,
                                env=child_env("studio-codex", root), input=system + "\n\n" + payload,
                                encoding="utf-8", errors="replace", capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode or not output.is_file():
            if re.search(r"rate.limit|usage.limit|quota", result.stderr, re.I):
                return "failed", "Codex usage limit reached. Check the account quota and retry."
            return "failed", "Codex returned no answer. Check codex login, CLI version and model availability."
        return answer(output.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired:
        return "failed", "Codex timed out."
    except OSError:
        return "failed", "Could not start Codex CLI or read its reply."


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _api_headers(base):
    headers = {"Content-Type": "application/json"}
    try:
        # Credentials are explicitly bound to an exact base URL on this machine.
        keys = json.loads(os.getenv("MEMDEX_STUDIO_API_KEYS") or "{}")
        if not isinstance(keys, dict):
            raise ValueError
        key = keys.get(base)
        if key:
            if not isinstance(key, str) or not key.isascii() or not key.isprintable():
                raise ValueError
            headers["Authorization"] = "Bearer " + key
    except ValueError:
        raise ValueError("Check the local MEMDEX_STUDIO_API_KEYS JSON settings.") from None
    return headers


def connection_headers(config):
    key = config.get("api_key")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key} if key else _api_headers(config["base"])
    provider = config.get("provider")
    if provider == "claude-api":
        headers["anthropic-version"] = "2023-06-01"
        if key:
            del headers["Authorization"]
            headers["x-api-key"] = key
    elif provider == "antigravity-api" or (provider == "gemini-api" and _is_native_gemini_base(config.get("base") or "")):
        resolved = key or gemini_api_key(config)
        headers.pop("Authorization", None)
        if resolved:
            headers["x-goog-api-key"] = resolved
    return headers


def compatible_choices(config):
    provider = config.get("provider")
    if provider == "antigravity-api":
        return list(ANTIGRAVITY_MODELS)
    base = base_url(config["base"])
    req = Request(base + "/models", headers=connection_headers(config))
    with build_opener(_NoRedirect()).open(req, timeout=3) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("The model list exceeded the size limit.")
    parsed = json.loads(raw)
    if isinstance(parsed, dict) and isinstance(parsed.get("data"), list):
        found = [row["id"] for row in parsed["data"] if isinstance(row, dict) and isinstance(row.get("id"), str)]
    elif isinstance(parsed, dict) and isinstance(parsed.get("models"), list):
        found = []
        for row in parsed["models"]:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                continue
            mid = row["name"].removeprefix("models/")
            if not mid.startswith(_DEPRECATED_GEMINI_PREFIXES):
                found.append(mid)
    else:
        raise ValueError("Unexpected model catalog format.")
    if provider == "gemini-api":
        return list(dict.fromkeys([*GEMINI_MODELS, *(m for m in found if not m.startswith(_DEPRECATED_GEMINI_PREFIXES))]))
    return found


def run_compatible(config, payload, system, timeout):
    provider = config.get("provider")
    if provider == "antigravity-api":
        return run_gemini_interactions(config, payload, system, timeout)
    base = base_url(config["base"])
    if provider == "gemini-api" and _is_native_gemini_base(base):
        return run_gemini_interactions(config, payload, system, timeout)
    try:
        headers = connection_headers(config)
    except ValueError as exc:
        return "failed", str(exc)
    data = {"model": config["model"], "stream": False, "messages": [
        {"role": "system", "content": system}, {"role": "user", "content": payload}]}
    endpoint = "/chat/completions"
    if provider == "claude-api":
        endpoint = "/messages"
        data = {"model": config["model"], "system": system, "max_tokens": 4096,
                "messages": [{"role":"user", "content":payload}]}
    elif provider == "openai-api":
        endpoint = "/responses"
        data = {"model": config["model"], "instructions": system, "input": payload, "store": False}
    req = Request(base + endpoint, data=json.dumps(data).encode(), headers=headers)
    try:
        with build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            return "failed", "The response exceeded the size limit."
        event = json.loads(raw)
        if provider == "claude-api":
            return answer("\n".join(b["text"] for b in event["content"] if b.get("type") == "text"),
                          event.get("stop_reason") == "max_tokens")
        if provider == "openai-api":
            if event.get("status") not in ("completed", "incomplete"):
                return "failed", "The Responses API did not complete this request."
            return answer("\n".join(b["text"] for item in event["output"] if item.get("type") == "message"
                                    for b in item["content"] if b.get("type") == "output_text"),
                          event["status"] == "incomplete")
        choice = event["choices"][0]
        return answer(choice["message"]["content"], choice.get("finish_reason") == "length")
    except HTTPError as exc:
        return "failed", f"API returned HTTP {exc.code}. Check the base URL, model ID and credentials."
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return "failed", "Could not read a model reply from this API."
