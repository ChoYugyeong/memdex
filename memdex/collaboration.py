"""Shared, bounded collaboration recipes for Studio and native agent sessions."""
import json
import time

MODES = {
    "direct": dict(name="Direct", ko="일반 대화", minimum=1,
                   summary="Selected AI answer independently.", summaryKo="선택한 AI가 각각 답해요.",
                   phases=["answer"]),
    "supervisor": dict(name="Supervisor", ko="감독·분담", minimum=2,
                       summary="A lead plans, teammates work, then the lead integrates.",
                       summaryKo="감독이 분담하고 팀원이 작업한 뒤 감독이 결과를 정리해요.",
                       phases=["plan", "work", "synthesis"]),
    "roundtable": dict(name="Roundtable", ko="동등 회의", minimum=2,
                       summary="Equal independent opinions, one review round, then a meeting record.",
                       summaryKo="모두 의견을 내고 서로 검토해요. 기록자는 합의와 이견을 함께 남겨요.",
                       phases=["opinion", "discussion", "synthesis"]),
    "review": dict(name="Draft & review", ko="작성·검토", minimum=2,
                   summary="An author drafts, peers review, then the author revises once.",
                   summaryKo="작성 → 동료 검토 → 한 번 수정. 근거와 남은 문제를 확인해요.",
                   phases=["draft", "review", "revision"]),
}
STAGES = {
    "answer": ("Answer", "답변"), "plan": ("Plan & assign", "계획·분담"),
    "work": ("Work", "작업"), "opinion": ("Independent opinion", "독립 의견"),
    "discussion": ("Peer discussion", "상호 검토"), "synthesis": ("Summary", "최종 정리"),
    "draft": ("Draft", "초안"), "review": ("Review", "검토"), "revision": ("Revision", "수정 결과"),
}


def catalog():
    return [dict(id=key, **value) for key, value in MODES.items()]


def validate(value, members):
    if value is None:
        value = {"mode": "direct"}
    if not isinstance(value, dict) or set(value) - {"mode", "lead"}:
        raise ValueError("Invalid collaboration settings.")
    mode = value.get("mode", "direct")
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("Unknown collaboration mode.")
    if len(members) < MODES[mode]["minimum"]:
        raise ValueError("이 협업 모드는 서로 다른 AI를 2개 이상 선택해야 해요.")
    if mode != "direct" and len(members) > 3:
        raise ValueError("협업 모드에는 AI를 최대 3개까지 선택하세요.")
    lead = value.get("lead") or (members[0] if members else "")
    if lead not in members:
        raise ValueError("감독·작성자·기록자는 참여 AI 중에서 선택하세요.")
    return dict(mode=mode, lead=lead)


def plan(config, members):
    """Stable order; independent rounds never see a sibling in the same round."""
    mode, lead = config["mode"], config["lead"]
    peers = [m for m in members if m != lead]
    if mode == "direct":
        return [(m, "answer") for m in members]
    if mode == "supervisor":
        return [(lead, "plan"), *[(m, "work") for m in peers], (lead, "synthesis")]
    if mode == "review":
        return [(lead, "draft"), *[(m, "review") for m in peers], (lead, "revision")]
    return [*[(m, "opinion") for m in members], *[(m, "discussion") for m in members], (lead, "synthesis")]


def guidance(mode):
    return {
        "direct": "Answer directly. Use one agent for a small task; do not recruit a team unnecessarily.",
        "supervisor": "Lead assigns distinct scoped deliverables and acceptance criteria. Workers report evidence and blockers. Lead integrates and verifies; reporting is not verification.",
        "roundtable": "Each peer gives an independent view before reading others. Each gets one equal review turn. The recorder records agreement, dissent, evidence and a proposed decision; it does not overrule peers or invent consensus.",
        "review": "Author drafts against explicit acceptance criteria. Other peers review independently with evidence. Author revises once, identifies accepted/rejected feedback and unresolved concerns. Do not claim independent verification for a self-review.",
    }[mode]


def native(store, project, action="modes", task_id=None, mode=None, members=None, lead=None):
    """Native agents coordinate through existing task/route/post tools, never auto-send here."""
    if action == "modes":
        return "\n".join(f"{key} ({v['ko']}): {guidance(key)}" for key, v in MODES.items())
    if action not in ("set", "status"):
        raise ValueError("Use modes, set or status.")
    if type(task_id) is not int or not store.db.execute(
            "SELECT 1 FROM tasks WHERE project=? AND id=?", (project.key, task_id)).fetchone():
        raise ValueError("Choose a task in this project.")
    with store.db:
        store.db.execute("""CREATE TABLE IF NOT EXISTS collaboration_tasks (
            project TEXT NOT NULL, task INTEGER NOT NULL, config TEXT NOT NULL,
            updated REAL NOT NULL, PRIMARY KEY(project,task))""")
        if action == "set":
            if not isinstance(members, list) or not members or any(not isinstance(m, str) for m in members) or len(set(members)) != len(members):
                raise ValueError("Choose unique registered session routes.")
            registered = {r[0] for r in store.db.execute("SELECT route FROM chat_routes WHERE project=?", (project.key,))}
            if not set(members) <= registered:
                raise ValueError("Use exact registered session_routes from this project.")
            config = validate(dict(mode=mode or "direct", lead=lead), members)
            config["members"] = members
            store.db.execute("INSERT INTO collaboration_tasks VALUES(?,?,?,?) ON CONFLICT(project,task) "
                             "DO UPDATE SET config=excluded.config,updated=excluded.updated",
                             (project.key, task_id, json.dumps(config), time.time()))
        row = store.db.execute("SELECT config FROM collaboration_tasks WHERE project=? AND task=?", (project.key, task_id)).fetchone()
    if row is None:
        return f"task #{task_id}: no collaboration mode recorded; use direct for simple work."
    config = json.loads(row[0])
    steps = plan(config, config["members"])
    return (f"task #{task_id}: {config['mode']}; lead/recorder={config['lead']}\n" +
            " → ".join(f"{stage}:{actor}" for actor, stage in steps) + "\n" + guidance(config["mode"]) +
            "\nMode saved; no messages sent. Use authorized post calls with task_id, exact to, reply_to and stable request_key. "
            "Limit the recipe to this one pass, wait for replies, report evidence, then verify and handoff. "
            "A mode does not authorize delegation or expand permissions.")
