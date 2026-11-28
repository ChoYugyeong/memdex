"""On-demand model delivery uses a durable message and a single claimed attempt."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from memdex import studio_auto as auto, studio_models
from memdex.project import resolve
from memdex.store import Store
from memdex.studio_messages import send
from memdex.studio_rpc import Studio


class AutoReplyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = resolve(self.root)
        self.path = self.root / "store.db"
        env = patch.dict(os.environ, {"MEMDEX_HOME": temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(str(self.path))
        self.addCleanup(self.store.close)
        launch = patch.object(auto.review, "launch")
        self.launch = launch.start()
        self.addCleanup(launch.stop)
        self.view = Studio(self.path, 20)
        self.token = self.view.select(self.project, True)["token"]

    def read(self, endpoint):
        return self.view.dispatch("read", dict(token=self.token, endpoint=endpoint))

    def send(self, provider="claude", text="question", key="once", **kwargs):
        return send(self.path, self.project, dict(to="model:"+provider, key=key, text=text, **kwargs))["id"]

    def test_empty_project_directory_and_concurrent_submission(self):
        rows = self.read("message/recipients")
        self.assertEqual({r["id"] for r in rows if r["direct"]}, set(auto.MODELS))
        self.launch.assert_not_called()
        with ThreadPoolExecutor(2) as pool:
            ids = list(pool.map(lambda _: self.send(), range(2)))
        self.assertEqual(ids[0], ids[1])
        self.launch.assert_called_once()
        self.assertEqual(self.read("state")["messages"][0]["auto"]["state"], "queued")
        with self.assertRaises(ValueError):
            self.send(text="changed")
        with patch.object(auto, "run_model", return_value=("completed", "reply")) as model:
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda _: auto.worker(self.path, ids[0], 1), range(2)))
        model.assert_called_once_with("model:claude","question")
        thread = self.read(f"thread/{ids[0]}")["messages"]
        self.assertEqual(len(thread),2)
        self.assertEqual((thread[0]["auto"]["state"],thread[1]["reply"],thread[1]["from"]),
                         ("completed",ids[0],"model:claude"))

    def test_reservation_failure_rolls_back_the_message(self):
        with patch.object(auto, "reserve", side_effect=RuntimeError("disk")):
            with self.assertRaises(RuntimeError):
                self.send()
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
        self.send()
        self.launch.assert_called_once()

    def test_followup_only_sends_the_selected_branch(self):
        root = self.send()
        self.send("qwen", "other project topic", "separate")
        with patch.object(auto, "run_model", return_value=("completed", "only this reply")):
            auto.worker(self.path,root,1)
        reply = self.read(f"thread/{root}")["messages"][1]["id"]
        sibling = self.send(text="sibling",key="sibling",reply=root)
        mid = self.send(text="follow up",key="follow",reply=reply)
        with patch.object(auto, "run_model", return_value=("completed", "last")) as model:
            auto.worker(self.path,mid,1)
        self.assertEqual(json.loads(model.call_args.args[1]),
                         [{"role":"user","content":"question"},{"role":"assistant","content":"only this reply"},
                          {"role":"user","content":"follow up"}])
        with self.assertRaises(ValueError):
            self.send("deepseek","cross-link","invalid",reply=sibling)

    def test_retry_is_scoped_and_two_windows_only_reserve_once(self):
        with patch.object(auto.review, "launch", side_effect=OSError("launch failed")):
            mid = self.send()
        ok = self.send("qwen",key="other")
        with patch.object(auto, "run_model", return_value=("completed","ok")):
            auto.worker(self.path,ok,1)
        self.assertEqual(self.read(f"thread/{mid}")["messages"][0]["auto"]["state"],"failed")
        retry = dict(id=mid,attempt=1)
        previous = self.read(f"thread/{ok}")["messages"]
        with self.assertRaises(ValueError):
            auto.retry(self.path,resolve(self.root/"different"),retry)
        with self.assertRaises(ValueError):
            auto.retry(self.path,self.project,dict(id=ok,attempt=1))
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:auto.retry(self.path,self.project,retry),range(2)))
        self.assertEqual(results,[dict(id=mid,attempt=2)]*2)
        self.assertEqual(self.launch.call_count,2)  # Qwen and the one Claude retry
        with patch.object(auto, "run_model", return_value=("completed","success")):
            auto.worker(self.path,mid,2)
        self.assertEqual(self.read(f"thread/{ok}")["messages"], previous)

    def test_interrupted_attempt_cannot_publish_a_late_answer(self):
        mid=self.send()
        def expire_and_retry(*args):
            with self.store.db:
                self.store.db.execute("UPDATE studio_model_attempts SET started=0 WHERE request=?",(mid,))
            self.assertEqual(self.read(f"thread/{mid}")["messages"][0]["auto"]["state"],"interrupted")
            auto.retry(self.path,self.project,dict(id=mid,attempt=1))
            return "completed","late reply"
        with patch.object(auto,"run_model",side_effect=expire_and_retry):
            auto.worker(self.path,mid,1)
        self.assertEqual(len(self.read(f"thread/{mid}")["messages"]),1)
        with patch.object(auto,"run_model",return_value=("completed","final reply")):
            auto.worker(self.path,mid,2)
        self.assertEqual(self.read(f"thread/{mid}")["messages"][1]["body"],"final reply")

    def test_group_membership_and_per_model_retry(self):
        members = ["model:claude", "model:deepseek"]
        root = self.send(models=members)
        self.assertEqual(self.send(models=list(reversed(members))), root)
        self.assertEqual(self.launch.call_count, 2)
        with patch.object(auto, "run_model", return_value=("completed", "first answer")):
            auto.worker(self.path, root, 1, members[0])
        with patch.object(auto, "run_model", return_value=("failed", "unavailable")):
            auto.worker(self.path, root, 1, members[1])
        retry = dict(id=root, attempt=1, model=members[1])
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: auto.retry(self.path, self.project, retry), range(2)))
        self.assertEqual(self.launch.call_count, 3)
        with patch.object(auto, "run_model", return_value=("completed", "second answer")):
            auto.worker(self.path, root, 2, members[1])
        thread = self.read(f"thread/{root}")["messages"]
        self.assertEqual([r["from"] for r in thread[1:]], members)
        self.assertEqual([r["reply"] for r in thread[1:]], [root, root])
        self.assertEqual([thread[0]["modelStatuses"][m]["attempt"] for m in members], [1, 2])

        def change(expected, new):
            return self.view.dispatch("write", dict(token=self.token, action="message/participants",
                                      body=dict(root=root, expected=expected, models=new)))
        self.assertEqual(change(members, []), [])
        with self.assertRaises(ValueError):
            self.send(key="stale", reply=root, models=members)
        with self.assertRaises(ValueError):
            change(members, [members[0]])
        self.assertEqual(self.send(models=members), root)  # recovery survives membership changes
        change([], ["model:qwen"])
        self.assertEqual(self.read("state")["participants"][root], ["model:qwen"])
        mid = self.send(key="follow", text="follow up", reply=thread[-1]["id"], models=["model:qwen"])
        with patch.object(auto, "run_model", return_value=("completed","ok")) as model:
            auto.worker(self.path, mid, 1)
        self.assertEqual(model.call_args.args[0], "model:qwen")
        self.assertEqual([t["content"] for t in json.loads(model.call_args.args[1])],
                         ["question","first answer","second answer","follow up"])
        self.assertEqual(self.launch.call_count, 4)

    def test_custom_models_are_project_scoped_and_support_group_delivery(self):
        def add(name, provider, model):
            return self.view.dispatch("write", dict(token=self.token, action="model/add",
                                      body=dict(name=name, provider=provider, model=model)))["id"]
        a = add("Local QA", "ollama", "qwen2.5:latest")
        b = add("Local QA 2", "ollama", "qwen2.5:latest")
        self.assertEqual(a, add("Local QA", "ollama", "qwen2.5:latest"))
        with self.assertRaises(ValueError):
            add("local qa", "ollama", "other")
        with self.assertRaises(ValueError):
            add("Codex", "codex", "other")
        self.assertEqual(self.read("state")["customModels"], {a:"Local QA", b:"Local QA 2"})
        self.assertIn(a, [r["id"] for r in self.read("message/recipients")])
        mid = self.send(models=[a,b,"model:codex"])
        for model in (a,b,"model:codex"):
            with patch.object(auto, "run_model", return_value=("completed","reply")) as run:
                auto.worker(self.path,mid,1,model)
            self.assertEqual(run.call_args.args[0],model)
            if model != "model:codex":
                self.assertEqual(run.call_args.args[2]["model"],"qwen2.5:latest")
        thread = self.read(f"thread/{mid}")["messages"]
        self.assertEqual({m["state"] for m in thread[0]["modelStatuses"].values()}, {"completed"})
        self.assertEqual([m["from"] for m in thread[1:]], [a,b,"model:codex"])
        single = self.send(key="custom-once", models=[a])
        self.assertEqual(self.read(f"thread/{single}")["messages"][0]["auto"]["state"], "queued")
        with self.assertRaises(ValueError):
            send(self.path, resolve(self.root/"other"), dict(to=a,key="bad",text="no"))

    def test_compatible_endpoint_credentials_stay_bound_to_base_url(self):
        from io import BytesIO
        for base in ("https://user:pass@example.com/v1","http://example.com/v1",
                     "https://example.com/v1?key=secret", "file:///tmp/model"):
            with self.assertRaises(ValueError):
                studio_models.base_url(base)
        first, second = "https://a.invalid/v1", "https://b.invalid/v1"
        with patch.dict(os.environ, {"MEMDEX_STUDIO_API_KEYS": json.dumps({first:"example-token"})}), \
             patch.object(studio_models,"build_opener") as build:
            for base in (first,second):
                build.return_value.open.return_value=BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')
                config=dict(base=base,model="example")
                self.assertEqual(studio_models.run_compatible(config,"hello","context",2),("completed","ok"))
                request=build.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, base+"/chat/completions")
                self.assertEqual(request.get_header("Authorization"), "Bearer example-token" if base==first else None)
        self.assertIsNone(studio_models._NoRedirect().redirect_request(None,None,302,"",{},second))

    def test_chat_model_changes_sync_but_queued_attempts_keep_original_choice(self):
        ai,peer="model:codex","model:claude"
        root=self.send(models=[ai,peer],variants={ai:"example-v1"})
        def choose(ai,expected,model):
            return self.view.dispatch("write", dict(token=self.token,action="model/select",
                                      body=dict(root=root,ai=ai,model=model,expected=expected)))
        choose(ai,"example-v1","example-v2")
        with self.assertRaises(ValueError):
            choose(ai,"example-v1","example-v3")
        self.assertEqual(self.read("state")["chatModels"][root],{ai:"example-v2"})
        with patch.object(auto,"run_model",return_value=("failed","offline")) as run:
            auto.worker(self.path,root,1,ai)
            self.assertEqual(run.call_args.args[2],{"provider":"codex","model":"example-v1"})
        auto.retry(self.path,self.project,dict(id=root,attempt=1,model=ai))
        with patch.object(auto,"run_model",return_value=("completed","ok")) as run:
            auto.worker(self.path,root,2,ai)
            self.assertEqual(run.call_args.args[2]["model"],"example-v1")
        with self.assertRaises(ValueError):
            self.send(key="follow",models=[ai,peer],reply=root,variants={ai:"example-v1"})
        self.assertEqual(len(self.read(f"thread/{root}")["messages"]),2)
        mid=self.send(key="follow",models=[ai,peer],reply=root,variants={ai:"example-v2"})
        with patch.object(auto,"run_model",return_value=("completed","ok")) as run:
            auto.worker(self.path,mid,1,ai)
            self.assertEqual(run.call_args.args[2]["model"],"example-v2")
            auto.worker(self.path,mid,1,peer)
            self.assertEqual(len(run.call_args.args),2)
        with self.assertRaises(ValueError):
            choose("model:qwen","","outside")
        choose(ai,"example-v2","")
        self.assertNotIn(root,self.read("state")["chatModels"])

    def test_deepseek_pro_choice_and_retry_of_preview_11_request(self):
        ai, peer = "model:deepseek", "model:claude"
        self.assertEqual(self.read("model/options/"+ai)["choices"], ["deepseek-flash", "deepseek-v4-pro"])
        mid = self.send(models=[ai, peer], variants={ai: "deepseek-pro"})
        with patch.object(auto.providers, "run_deepseek", return_value=("failed", "INVALID_REQUEST")):
            auto.worker(self.path, mid, 1, ai)
        with patch.object(auto.review, "run_claude", return_value=("completed", "Claude reply")) as claude:
            auto.worker(self.path, mid, 1, peer)
            auto.retry(self.path, self.project, dict(id=mid, attempt=1, model=ai))
            with patch.object(auto.providers, "run_deepseek", return_value=("completed", "Pro reply")) as deepseek:
                auto.worker(self.path, mid, 2, ai)
            claude.assert_called_once()
        self.assertEqual(deepseek.call_args.args[2], "deepseek-v4-pro")
        replies = self.read(f"thread/{mid}")["messages"][1:]
        self.assertEqual([row["from"] for row in replies], [peer, ai])

    def test_project_tabs_and_qwen_subscription_route(self):
        self.assertEqual(self.read("state")["modelTabs"], ["model:qwen", "model:gemini", "model:antigravity", "model:deepseek"])
        def write(action, body):
            return self.view.dispatch("write", dict(token=self.token, action=action, body=body))
        model = "qwen-subscription/qwen4-max"
        ai = write("model/add", dict(name="qwen4-max", provider="qwen-code", model=model))["id"]
        self.assertIn(ai, self.read("state")["modelTabs"])
        write("model/tab", dict(ai=ai, visible=False))
        write("model/tab", dict(ai="model:qwen", visible=False))
        self.assertIn(ai, self.read("state")["customModels"])
        self.assertEqual(write("model/tab", dict(ai=ai, visible=True)), ["model:gemini", "model:antigravity", "model:deepseek", ai])
        other = resolve(self.root / "other")
        self.assertEqual(studio_models.visible_tabs(self.path, other, {}), ["model:qwen", "model:gemini", "model:antigravity", "model:deepseek"])
        with self.assertRaises(ValueError):
            studio_models.set_tab(self.path, other, dict(ai=ai, visible=True))
        with patch.object(studio_models, "qwen_command", return_value="qwen"), patch.object(
                studio_models.subprocess, "run") as cli:
            cli.return_value.returncode = 0
            cli.return_value.stdout = "MODEL\nqwen4-max (" + model + ")\n"
            self.assertEqual(self.read("model/qwen-code"), {model: "qwen4-max"})
            self.assertEqual(self.read("model/options/"+ai)["choices"], [model])
            with patch.object(auto.providers, "local_json", side_effect=OSError("Ollama offline")):
                choices = self.read("model/options/model:qwen")
                route = choices["choices"][0]
                self.assertEqual(choices["labels"][route], "qwen4-max · Qwen Code")
                self.assertFalse(choices["unavailable"])
            with patch.object(studio_models, "run_qwen_code", return_value=("completed", "ok")) as qwen:
                auto.run_model("model:qwen", "question", {"provider":"qwen","model":route})
                self.assertEqual(qwen.call_args.args[2], model)
            mid = self.send(models=[ai])
            cli.return_value.stdout = 'Skill command renamed.\n{"type":"result","result":"hello"}'
            auto.worker(self.path, mid, 1)
            self.assertIn(model, cli.call_args.args[0])
            self.assertEqual(self.read(f"thread/{mid}")["messages"][-1]["body"], "hello")

    def test_gemini_catalog_and_selected_model(self):
        with patch.object(studio_models, "gemini_command", return_value=["gemini"]), patch.object(
                studio_models.subprocess, "run") as cli:
            cli.return_value.returncode = 0
            cli.return_value.stdout = '[{"modelId":"gemini-example","displayName":"Gemini Example"}]'
            self.assertEqual(self.read("model/gemini"), {"gemini-example":"Gemini Example"})
            opts = self.read("model/options/model:gemini")
            self.assertEqual(opts["choices"][0], "gemini-example")
            self.assertIn("antigravity/gemini-4-argon", opts["choices"])
            self.assertIn("gemini-api/gemini-4-carbon", opts["choices"])
            self.assertIn("gemini-api/gemma-4-31b-it", opts["choices"])
            mid=self.send(models=["model:gemini"],variants={"model:gemini":"gemini-example"})
            cli.return_value.stdout='{"response":"hello"}'
            auto.worker(self.path,mid,1)
            self.assertIn("gemini-example",cli.call_args.args[0])
            self.assertEqual(self.read(f"thread/{mid}")["messages"][-1]["body"],"hello")
            cli.return_value.returncode=1
            cli.return_value.stderr="IneligibleTierError: UNSUPPORTED_CLIENT"
            state,error=studio_models.run_gemini(self.root,"question","gemini-example","system",5)
            self.assertEqual(state,"failed")
            self.assertIn("UNSUPPORTED_CLIENT",error)

    def test_antigravity_cli_and_managed_agent_gemini_models(self):
        from io import BytesIO
        self.assertIn("gemini-4-carbon", self.read("model/antigravity"))
        self.assertIn("gemini-4-hydrogen", self.read("model/gemini-catalog"))
        opts = self.read("model/options/model:antigravity")
        self.assertEqual(opts["provider"], "antigravity")
        self.assertIn("gemini-4-argon", opts["choices"])
        self.assertIn("gemini-3.8-flash", opts["choices"])
        with patch.object(studio_models, "antigravity_command", return_value=["agy"]), patch.object(
                studio_models.subprocess, "run") as cli:
            cli.return_value.returncode = 0
            cli.return_value.stdout = '{"event":"result","result":{"status":"SUCCESS","response":"antigravity cli reply"}}'
            cli.return_value.stderr = ""
            mid = self.send(models=["model:antigravity"], variants={"model:antigravity": "gemini-4-argon"})
            auto.worker(self.path, mid, 1)
            argv = cli.call_args.args[0]
            self.assertIn("--model", argv)
            self.assertIn("gemini-4-argon", argv)
            self.assertEqual(self.read(f"thread/{mid}")["messages"][-1]["body"], "antigravity cli reply")
        # Fallback to Antigravity Managed Agent via Gemini Interactions API (v1beta) when agy CLI is unavailable.
        steps_resp = json.dumps({
            "status": "completed",
            "steps": [
                {"type": "thought", "signature": "sig"},
                {"type": "model_output", "content": [{"type": "text", "text": "managed agent reply"}]},
            ],
        }).encode("utf-8")
        with patch.object(studio_models, "antigravity_command", side_effect=ValueError("missing")), \
             patch.dict(os.environ, {"GEMINI_API_KEY": "test-gemini-key"}), \
             patch.object(studio_models, "build_opener") as build:
            build.return_value.open.return_value = BytesIO(steps_resp)
            state, body = studio_models.run_gemini(self.root, "hello", "antigravity/gemini-4-carbon", "sys", 10)
            self.assertEqual((state, body), ("completed", "managed agent reply"))
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, "https://generativelanguage.googleapis.com/v1beta/interactions")
            self.assertEqual(req.get_header("X-goog-api-key"), "test-gemini-key")
            sent = json.loads(req.data.decode("utf-8"))
            self.assertEqual(sent["agent"], studio_models.ANTIGRAVITY_AGENT)
            self.assertEqual(sent["environment"], "remote")
            self.assertEqual(sent["agent_config"], {"type": "antigravity", "model": "gemini-4-carbon"})
        # Native Gemini Interactions API (v1) for gemini-api/ routed models.
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-gemini-key"}), \
             patch.object(studio_models, "build_opener") as build:
            build.return_value.open.return_value = BytesIO(json.dumps({
                "status": "incomplete",
                "steps": [{"type": "model_output", "content": [{"type": "text", "text": "partial gemini 4"}]}],
            }).encode("utf-8"))
            state, body = studio_models.run_gemini(self.root, "hello", "gemini-api/gemini-4-hydrogen", "sys", 10)
            self.assertEqual(state, "truncated")
            self.assertIn("partial gemini 4", body)
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, "https://generativelanguage.googleapis.com/v1/interactions")
            sent = json.loads(req.data.decode("utf-8"))
            self.assertEqual(sent["model"], "gemini-4-hydrogen")
            self.assertFalse(sent["store"])

    def test_qwen_picker_excludes_embedding_only_models(self):
        catalog = [{"models":[{"name":"qwen-chat"},{"name":"embedding-only"}]},
                   {"capabilities":["completion","tools"]},{"capabilities":["embedding"]}]
        with patch.object(auto.providers, "local_json", side_effect=catalog), patch.object(
                studio_models, "qwen_choices", return_value={}):
            self.assertEqual(self.read("model/options/model:qwen")["choices"], ["qwen-chat"])

    def test_custom_participant_model_options_and_override_keep_connection(self):
        register=dict(name="Local custom",provider="compatible",base="http://localhost:1234/v1",model="original")
        ai=studio_models.register(self.path,self.project,register)["id"]
        with patch.object(studio_models,"compatible_choices",return_value=["alternate","alternate","bad id"]):
            self.assertEqual(self.read("model/options/"+ai),dict(provider="compatible",default="original",
                             choices=["alternate"],unavailable=False))
        mid=self.send(models=[ai],variants={ai:"alternate"})
        with patch.object(studio_models,"run_compatible",return_value=("completed","ok")) as run:
            auto.worker(self.path,mid,1)
        config=run.call_args.args[0]
        self.assertEqual((config["provider"],config["base"],config["model"]),("compatible",register["base"],"alternate"))
        self.assertEqual(studio_models.listing(self.path,self.project)[ai]["model"],"original")
        with self.assertRaises(ValueError):
            self.send(key="bad",models=[ai],variants={"model:qwen":"other"})

    def test_ollama_existing_service_does_not_spawn_and_missing_model_is_reported(self):
        with patch.object(auto.socket,"create_connection"), patch.object(auto.subprocess,"Popen") as start:
            auto._ensure_ollama()
        start.assert_not_called()
        with patch.object(auto,"_ensure_ollama"), patch.object(auto.providers,"run_ollama",return_value=("failed","model missing")):
            mid=self.send("qwen")
            auto.worker(self.path,mid,1)
        self.assertEqual(self.read(f"thread/{mid}")["messages"][0]["auto"]["error"],"model missing")

    def test_stopped_ollama_is_started_locally_on_demand(self):
        from unittest.mock import MagicMock
        with patch.object(auto.socket, "create_connection", side_effect=[ConnectionRefusedError(), MagicMock()]), \
             patch.object(auto.shutil, "which", return_value="C:/Ollama/ollama.exe"), \
             patch.object(auto.subprocess, "Popen") as start:
            auto._ensure_ollama()
        self.assertEqual(start.call_args.args[0], ["C:/Ollama/ollama.exe", "serve"])
        self.assertEqual(start.call_args.kwargs["env"]["OLLAMA_HOST"], "127.0.0.1:11434")
