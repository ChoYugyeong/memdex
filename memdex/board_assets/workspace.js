"use strict";

const el = id => document.getElementById(id);
const words = {
  skip:["Skip to messages","메시지로 이동"], explorer:["Explorer","탐색기"], messages:["Messages","메시지"],
  thread:["Conversation","대화 흐름"], tasks:["Task tree","작업 트리"], sessions:["AI sessions","AI 세션"],
  team:["Team","팀"], seatModel:["Model","모델"], seatDefault:["agent default","에이전트 기본 모델"],
  seatDoes:["Role","역할"], seatGuide:["Guide note","지침 메모"], seatGuideGone:["archived: point it at a current note","보관됨: 현재 메모로 다시 지정하세요"], seatTasks:["Open tasks through this seat","이 자리로 배정된 열린 작업"],
  seatNone:["none","없음"], seatLaunched:["Memdex starts this agent on the seat's model.","Memdex가 이 자리의 모델로 직접 실행해요."],
  seatOwn:["Its own app starts this agent; the model is a note.","자기 앱에서 실행돼요. 모델은 참고용 메모예요."],
  seatMachine:["Default for every project","모든 프로젝트 기본값"],
  all:["All messages","전체 메시지"], older:["Load earlier messages","이전 메시지 더 보기"],
  pause:["Pause","일시정지"], resume:["Resume","다시 시작"], live:["Live","실시간"], paused:["Paused","일시정지됨"],
  retry:["Reconnecting","재연결 중"], loading:["Loading…","불러오는 중…"], failure:["Could not load. Try again.","불러오지 못했어요. 다시 시도하세요."],
  search:["Search message previews","메시지 미리보기 검색"], offline:["Snapshot","스냅샷"], emptyTasks:["No tasks yet.","등록된 작업이 없어요."],
  emptySessions:["No sessions yet.","등록된 세션이 없어요."], emptyMessages:["No messages recorded in Memdex yet.","Memdex로 주고받은 메시지가 아직 없어요."],
  noMatch:["No matching messages on the loaded pages.","불러온 메시지 중 일치하는 항목이 없어요."],
  dayToday:["Today","오늘"], dayYesterday:["Yesterday","어제"], dayWeek:["Last 7 days","지난 7일"],
  dayMonth:["Last 30 days","지난 30일"], dayOlder:["Older","이전"],
  olderSessions:["Earlier sessions","이전 세션"], hideOlderSessions:["Hide earlier sessions","이전 세션 접기"],
  select:["Select a message to read its conversation.","메시지를 선택하면 원문과 답장을 볼 수 있어요."],
  everyone:["Everyone","전체"], reply:["Reply to","답장 대상"], task:["Task","작업"], context:["Context at send time","발신 당시 작업 기록"],
  owner:["Owner","담당"], blocker:["Blocked by","차단 사유"], criterion:["Acceptance","완료 기준"],
  expand:["Expand","펼치기"], collapse:["Collapse","접기"], local:["Local workspace","로컬 작업 공간"],
  todo:["To do","할 일"], in_progress:["In progress","진행 중"], blocked:["Blocked","차단됨"],
  reported:["Reported","결과 보고"], verified:["Verified","검증 완료"], self_verified:["Self-verified","자체 검증"],
  dropped:["Dropped","폐기"], dropReason:["Dropped, not done","하지 않고 닫음"],
  stepReport:["Reported","보고"], stepSelf:["Self-check","자기 확인"], stepPeer:["Peer check","교차 확인"],
  stepWaiting:["waiting","대기"], stepBy:["by","확인자"], seat:["Seat","자리"], history:["History","이력"],
  handover:["handed to","넘김"], unassigned:["no owner","담당 없음"],
  barLive:["live sessions","활동 중 세션"], barClaims:["file claims","파일 잠금"], barBlocked:["blocked","차단"],
  barWaiting:["awaiting check","확인 대기"], barHint:["Seen in the last 10 minutes / held files / blocked tasks / reported tasks nobody has checked",
    "최근 10분 안에 보인 세션 / 잠긴 파일 / 차단된 작업 / 보고됐지만 아직 확인되지 않은 작업"],
  ev_created:["created","등록"], ev_start:["started","시작"], ev_block:["blocked","차단"], ev_report:["reported","보고"],
  ev_verify:["checked","확인"], ev_reopen:["reopened","다시 열림"], ev_assign:["assigned","배정"],
  ev_drop:["dropped","폐기"], ev_auto_dropped:["dropped (goal dropped)","폐기(상위 작업 폐기)"],
  ev_auto_started:["started (child began)","시작(하위 작업 시작)"], ev_auto_reopened:["reopened (child reopened)","다시 열림(하위 작업)"]
};
if (window.memdexStudio) Object.assign(words, {
  showReply:["View new reply","새 답장 보기"], newReply:["A new reply is available.","새 답장이 도착했어요."],
  all:["All chats","전체 대화"], messages:["Chat list","채팅 목록"], search:["Search project chats","프로젝트 대화 검색"],
  emptyMessages:["Start this project's first chat below.","아래 입력창에서 프로젝트의 첫 대화를 시작하세요."]
});
let korean = navigator.language.toLowerCase().startsWith("ko");
const t = key => words[key]?.[korean ? 1 : 0] ?? key;
const node = (tag, cls, text) => {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (text !== undefined) item.textContent = text;
  return item;
};
function button(cls, key, selected, action) {
  const item = node("button", cls);
  item.type = "button";
  item.dataset.key = key;
  item.setAttribute("aria-current", String(selected));
  item.addEventListener("click", action);
  return item;
}
const archive = el("archive") ? JSON.parse(el("archive").textContent) : null;
const desktopSession = el("desktop-session")?.value || window.memdexStudio?.token;
async function desktopAPI() {
  if (window.memdexStudio) return window.memdexStudio;
  if (!window.pywebview?.api?.read) {
    await new Promise(resolve => window.addEventListener("pywebviewready", resolve, {once:true}));
  }
  return window.pywebview.api;
}
const archivedById = new Map(), archivedReplies = new Map();
if (archive) {
  for (const m of archive.messages) {
    archivedById.set(m.id,m);
    if (!archivedReplies.has(m.reply)) archivedReplies.set(m.reply,[]);
    archivedReplies.get(m.reply).push(m);
  }
}
function archivedPage(endpoint) {
  const [action, rawId] = endpoint.split("/"), id = Number(rawId);
  if (action === "thread") {
    let root = archivedById.get(id);
    const visited = new Set();
    while (root && archivedById.has(root.reply) && !visited.has(root.id)) {
      visited.add(root.id); root = archivedById.get(root.reply);
    }
    const result = new Map(), pending = root ? [root] : [];
    while (pending.length) {
      const msg = pending.pop();
      if (result.has(msg.id)) continue;
      result.set(msg.id,msg);
      for (const child of archivedReplies.get(msg.id) || []) pending.push(child);
    }
    return {messages:[...result.values()].sort((a,b) => a.id-b.id)};
  }
  const rows = action === "history" ? archive.messages.filter(m => m.id < id) : archive.messages;
  return {project:archive.project, tasks:archive.tasks, sessions:archive.sessions, team:archive.team || [],
          events:archive.events || [], claims:archive.claims || 0,
          messages:rows.slice(0,archive.pageSize).map(m => ({...m, body:m.body.replace(/\s+/g," ").slice(0,240)})),
          more:rows.length > archive.pageSize};
}
async function request(endpoint) {
  if (archive) return archivedPage(endpoint);
  if (desktopSession) return (await desktopAPI()).read(desktopSession, endpoint);
  const response = await fetch("api/" + endpoint, {cache:"no-store"});
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
let data = {tasks:[], sessions:[], messages:[], more:false}, history = new Map();
let scope = {type:"all"}, selected = null, thread = [], threadStatus = "select";
let more = false, paging = false, paused = false, status = "loading", lastState = "";
let threadRequest = 0, refreshing = false, findEarlier = false;
let openingEntry = null;
const folded = new Set();
let studioNewChat = false;
let studioModelTab = "";
const directModels = {"model:claude":"Claude", "model:codex":"Codex", "model:qwen":"Qwen", "model:deepseek":"DeepSeek", "model:gemini":"Gemini", "model:antigravity":"Antigravity"};

function modelName(key) { return Object.hasOwn(directModels,key) ? directModels[key] : Object.hasOwn(data.customModels || {},key) ? data.customModels[key] : null; }
function modelTargets(key) {
  if (modelName(key)) return [key];
  if (!key?.startsWith("models:")) return [];
  return key.slice(7).split("+").map(name=>"model:"+name).filter(modelName);
}
const seatAliases = {codex:["codex","gpt"], qwen:["qwen","qwen-code"]};
function seatsFor(key) {
  const seats = data.team || [];
  if (!key || !seats.length) return [];
  const names = [];
  for (const target of modelTargets(key).length ? modelTargets(key) : [key]) {
    const direct = target.startsWith("model:");
    const base = (direct ? target.slice(6) : session(target)?.agent || target).toLowerCase().split("@")[0].split("/")[0];
    names.push(...(direct && seatAliases[base] || [base]));
  }
  return seats.filter(seat => names.includes(seat.agent));
}
function seatGuide(seat) {
  const guide = seat.guide;
  if (!guide) return "";
  return t("seatGuide")+" · #"+guide.id+(guide.title ? " "+guide.title : "")+(guide.archived ? " ("+t("seatGuideGone")+")" : "");
}
function seatChip(seat, full) {
  const chip = node("span","seat-role", full ? [seat.role, seat.agent, seat.model].filter(Boolean).join(" · ") : seat.role);
  chip.title = [t("team")+" · "+seat.role, seat.agent, seat.model || t("seatDefault"), seat.does].filter(Boolean).join(" · ");
  return chip;
}
const stateMarks = {todo:"○", in_progress:"◐", blocked:"✕", reported:"△", self_verified:"✓", verified:"✓✓", dropped:"⊘"};
function stateMark(status) {
  const mark = node("span","task-state",stateMarks[status] || "○");
  mark.dataset.status = status;
  mark.setAttribute("role","img");
  mark.setAttribute("aria-label", t(status));
  return mark;
}
function taskCard(task) {
  const card = node("div","task-card"), head = node("div","task-head");
  const status = node("span","task-status"); status.dataset.status = task.status;
  status.append(stateMark(task.status), node("span","",t(task.status)));
  head.append(status, node("span","task-fact",t("owner")+" · "+(task.owner || t("unassigned"))));
  const seat = (data.team || []).find(item => item.tasks.includes(task.id));
  if (seat) head.append(seatChip(seat, false));
  card.append(head);
  const steps = node("ol","task-steps");
  const step = (label, done, who, when, evidence) => {
    const li = node("li","task-step"); li.dataset.done = String(done);
    li.append(node("span","task-step-mark",done ? "✓" : "–"),
              node("span","task-step-name",label + " · " + (done ? [who, when && date(when,true)].filter(Boolean).join(" · ") : t("stepWaiting"))));
    if (done && evidence) li.append(node("p","task-evidence",evidence));
    steps.append(li);
  };
  // A dropped task waits for no check: show the report it had, if any, and none of the "waiting" steps.
  const isDropped = task.status === "dropped";
  const reportedDone = ["reported","self_verified","verified"].includes(task.status) || (isDropped && !!task.reported_at);
  if (!isDropped || reportedDone) step(t("stepReport"), reportedDone, task.reporter, task.reported_at, task.report_evidence);
  const self = task.status === "self_verified", peer = task.status === "verified";
  if (!isDropped) {
    step(t("stepSelf"), self, task.verifier, task.verified_at, self ? task.verification_evidence : "");
    step(t("stepPeer"), peer, task.verifier, task.verified_at, peer ? task.verification_evidence : "");
  }
  if (steps.children.length) card.append(steps);
  const dropped = isDropped && [task.dropper, task.drop_reason].filter(Boolean).join(" · ");
  for (const [label, value] of [[t("dropReason"), dropped], [t("blocker"), task.blocker], [t("criterion"), task.criterion]]) {
    if (!value) continue;
    const row = node("p","task-fact"); row.append(node("strong","",label+" · "), value); card.append(row);
  }
  const events = (data.events || []).filter(item => item.task === task.id).reverse();
  if (events.length) {
    const fold = node("details","task-history"); fold.dataset.id = "task-history";
    fold.open = taskHistoryOpen;
    fold.addEventListener("toggle", () => { taskHistoryOpen = fold.open; });
    fold.append(node("summary","",t("history")+" · "+events.length));
    const list = node("ol","task-events");
    for (const event of events) {
      const li = node("li","task-event"); li.dataset.action = event.action;
      const what = event.action === "assign"
        ? event.actor + " → " + event.detail.replace(/^assigned to /,"") + " · " + t("handover")
        : event.actor + " · " + t("ev_"+event.action) + (event.detail && event.action !== "created" ? " · " + event.detail : "");
      li.append(node("span","small",date(event.at,true)), node("span","task-event-text",what));
      list.append(li);
    }
    fold.append(list); card.append(fold);
  }
  return card;
}
let taskHistoryOpen = false;
function pane(name) {
  document.body.dataset.pane = name;
  document.querySelectorAll("[data-pane-target]").forEach(b =>
    b.setAttribute("aria-current", String(b.dataset.paneTarget === name)));
  if (name === "reader" && openingEntry !== null) requestAnimationFrame(alignOpeningEntry);
}
function setScope(type, key) {
  if (window.memdexStudio) studioNewChat=true;
  scope = {type, key}; choose(null); el("search").value = ""; el("feed-scroll").scrollTop = 0;
  pane("feed"); render();
  if (window.memdexStudio) document.dispatchEvent(new Event("studio-scope-change"));
}
function session(key) { return data.sessions.find(item => item.key === key); }
function agent(key) {
  if (!key) return t("everyone");
  if (modelTargets(key).length) return modelTargets(key).map(modelName).join(" · ");
  const name = session(key)?.agent || key;
  if (name === "studio-user") return korean ? "Studio 사용자" : "Studio user";
  return name.startsWith("route:") ? "…"+name.slice(-8) : name.split("@")[0];
}
function identity(key) {
  if (modelTargets(key).length) return modelTargets(key).map(modelName).join(" · ");
  const chat = session(key);
  if (chat?.agent === "studio-user") return agent(key);
  return chat && key.startsWith("route:") ? chat.agent + " · " + key.slice(-8) : key || t("everyone");
}
const dateFormats = new Map();
function date(stamp, full=false) {
  if (stamp == null) return "";
  const when = new Date(stamp * 1000), now = new Date();
  if (!Number.isFinite(when.getTime())) return "";
  const showYear = full || when.getFullYear() !== now.getFullYear();
  const showDay = showYear || when.getMonth() !== now.getMonth() || when.getDate() !== now.getDate();
  const locale = korean ? "ko-KR" : "en";
  const key = locale + (full ? "-full" : showYear ? "-year" : showDay ? "-day" : "-time");
  if (!dateFormats.has(key)) {
    dateFormats.set(key, new Intl.DateTimeFormat(locale, {
      ...(showYear && {year:"numeric"}), ...(showDay && {month:"short", day:"numeric"}),
      ...((full || !showYear) && {hour:"numeric", minute:"2-digit"})
    }));
  }
  return dateFormats.get(key).format(when);
}
// A list row has room for one short stamp: the time today, the day this year, the date before that.
function listDate(stamp) {
  if (stamp == null) return "";
  const when = new Date(stamp * 1000), now = new Date();
  if (!Number.isFinite(when.getTime())) return "";
  if (when.toDateString() === now.toDateString()) return date(stamp);
  const sameYear = when.getFullYear() === now.getFullYear();
  const key = (korean ? "ko-KR" : "en") + (sameYear ? "-listday" : "-listyear");
  if (!dateFormats.has(key)) dateFormats.set(key, new Intl.DateTimeFormat(korean ? "ko-KR" : "en",
    sameYear ? {month:"short", day:"numeric"} : {year:"2-digit", month:"numeric", day:"numeric"}));
  return dateFormats.get(key).format(when);
}
function daySection(stamp) {
  const start = new Date(); start.setHours(0,0,0,0);
  const days = Math.ceil((start.getTime() - stamp * 1000) / 86400000);
  return days <= 0 ? "dayToday" : days === 1 ? "dayYesterday" : days <= 7 ? "dayWeek" : days <= 30 ? "dayMonth" : "dayOlder";
}
function textUI() {
  document.documentElement.lang = korean ? "ko" : "en";
  document.querySelectorAll("[data-text]").forEach(item => {
    if (words[item.dataset.text]) item.textContent = t(item.dataset.text);
  });
  el("language").textContent = korean ? "EN" : "한국어";
  el("search").placeholder = t("search");
  el("search").setAttribute("aria-label", t("search"));
  statusBar();
  showStatus();
}
function showStatus() {
  const current = archive ? "offline" : paused ? "paused" : status;
  if (el("connection").textContent !== t(current)) el("connection").textContent = t(current);
  el("connection").dataset.state = current;
  el("pause").textContent = t(paused ? "resume" : "pause");
  el("pause").hidden = Boolean(archive);
  el("pause").setAttribute("aria-pressed", String(paused));
}
function statusBar() {
  const now = Date.now()/1000, count = status => data.tasks.filter(task => task.status === status).length;
  const facts = [[t("barLive"), data.sessions.filter(chat => chat.agent !== "studio-user").filter(chat => now - Number(chat.seen) < 600).length],
                 [t("barClaims"), data.claims || 0], [t("barBlocked"), count("blocked")], [t("barWaiting"), count("reported")]];
  const bar = el("project-status");
  bar.title = t("barHint");
  bar.replaceChildren(node("span","bar-fact",t("local")), ...facts.map(([name, value]) => {
    const fact = node("span","bar-fact",name+" "+value);
    fact.dataset.zero = String(!value);
    return fact;
  }));
}
let olderSessionsOpen = false;
function explorer() {
  statusBar();
  el("all").setAttribute("aria-current", String(scope.type === "all"));
  el("task-count").textContent = data.tasks.length;
  const aiSessions = data.sessions.filter(chat => chat.agent !== "studio-user");
  el("session-count").textContent = aiSessions.length;
  const children = new Map(), ids = new Set(data.tasks.map(task => task.id));
  for (const task of data.tasks) {
    const parent = ids.has(task.parent_id) ? task.parent_id : null;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent).push(task);
  }
  function tree(parent) {
    const ul = node("ul", "tree");
    for (const task of children.get(parent) || []) {
      const li = node("li"), line = node("div", "task-line");
      if (children.has(task.id)) {
        const closed = folded.has(task.id);
        const toggle = button("toggle", "fold-" + task.id, false, () => {
          if (closed) folded.delete(task.id); else folded.add(task.id);
          render();
        });
        toggle.textContent = closed ? "▸" : "▾";
        toggle.setAttribute("aria-label", t(closed ? "expand" : "collapse") + " " + task.title);
        toggle.setAttribute("aria-expanded", String(!closed)); line.append(toggle);
      } else {line.append(node("span","leaf"));}
      const item = button("nav-row", "task-" + task.id, scope.type === "task" && scope.key === task.id,
                          () => setScope("task", task.id));
      item.title = "#" + task.id + " · " + task.title + " · " + t(task.status);
      item.append(stateMark(task.status), node("span","small","#"+task.id), node("span","nav-name",task.title));
      line.append(item); li.append(line);
      if (children.has(task.id) && !folded.has(task.id)) li.append(tree(task.id));
      ul.append(li);
    }
    return ul;
  }
  el("tasks").replaceChildren(data.tasks.length ? tree(null) : node("p","empty",t("emptyTasks")));
  const seats = data.team || [];
  el("team-section").hidden = !seats.length;
  el("team-count").textContent = seats.length;
  el("team").replaceChildren(...seats.map(seat => {
    const item = button("nav-row", "seat-" + seat.role, scope.type === "seat" && scope.key === seat.role,
                        () => setScope("seat", seat.role));
    const name = node("span","session-text");
    name.append(node("span","nav-name",seat.agent), node("span","secondary",seat.model || t("seatDefault")));
    item.title = [seat.role, seat.agent, seat.model, seat.does].filter(Boolean).join(" · ");
    item.append(node("span","seat-role",seat.role), name);
    if (seat.tasks.length) {
      const open = node("span","seat-open",String(seat.tasks.length));
      open.setAttribute("aria-label", t("seatTasks") + ": " + seat.tasks.length);
      item.append(open);
    }
    return item;
  }));
  // Studio lists a week of sessions; the rest wait behind one row. What a session is about says more than its id.
  const inStudio = Boolean(window.memdexStudio), weekAgo = Date.now()/1000 - 7*86400;
  const current = chat => scope.type === "chat" && scope.key === chat.key;
  const recent = inStudio ? aiSessions.filter(chat => Number(chat.seen) >= weekAgo || current(chat)) : aiSessions;
  const chats = (olderSessionsOpen ? aiSessions : recent).map(chat => {
    const item = button("nav-row", "chat-" + chat.key, current(chat), () => setScope("chat", chat.key));
    const name = node("span","session-text");
    const sub = inStudio && chat.label ? [seatsFor(chat.key).map(seat => seat.role).join("/"), chat.label] :
                [seatsFor(chat.key).map(seat => seat.role).join("/"), chat.checkout,
                 chat.task ? "#"+chat.task : chat.key.startsWith("route:") ? chat.key.slice(-8) : ""];
    name.append(node("span","nav-name",agent(chat.key)), node("span","secondary",sub.filter(Boolean).join(" · ")));
    item.title = [identity(chat.key), chat.label, date(chat.seen,true)].filter(Boolean).join(" · ");
    const dot = node("span", "dot");
    dot.dataset.seen = chat.seen || 0;
    item.append(dot, name);
    return item;
  });
  if (recent.length < aiSessions.length) {
    const more = node("button","nav-row more-sessions", olderSessionsOpen ? t("hideOlderSessions")
      : t("olderSessions") + " · " + (aiSessions.length - recent.length));
    more.type = "button";
    more.setAttribute("aria-expanded", String(olderSessionsOpen));
    more.onclick = () => { olderSessionsOpen = !olderSessionsOpen; explorer(); el("sessions").querySelector(".more-sessions")?.focus(); };
    chats.push(more);
  }
  el("sessions").replaceChildren(...(chats.length ? chats : [node("p","empty",t("emptySessions"))]));
  presence();
}
function presence() {
  document.querySelectorAll(".dot[data-seen]").forEach(dot =>
    dot.classList.toggle("on", Date.now()/1000 - Number(dot.dataset.seen) < 600));
}
function feed() {
  let title = t("all"), details = "", taskIds, card = null;
  if (studioModelTab) title = modelName(studioModelTab) || title;
  if (scope.type === "chat") {
    const chat = session(scope.key);
    title = agent(scope.key);
    details = [identity(scope.key), chat?.label, chat?.task ? t("task")+" #"+chat.task : ""].filter(Boolean).join(" · ");
  } else if (scope.type === "task") {
    const task = data.tasks.find(item => item.id === scope.key);
    if (task) {
      title = "#"+task.id+" "+task.title;
      card = taskCard(task);
    }
    taskIds = new Set([scope.key]);
    const descendants = [scope.key];
    while (descendants.length) {
      const parent = descendants.pop();
      for (const item of data.tasks) if (item.parent_id === parent && !taskIds.has(item.id)) {
        taskIds.add(item.id); descendants.push(item.id);
      }
    }
  }
  if (scope.type === "seat") {
    const seat = (data.team || []).find(item => item.role === scope.key);
    taskIds = new Set(seat ? seat.tasks : []);
    if (seat) {
      title = seat.role + " · " + seat.agent;
      details = [t("seatModel")+" · "+(seat.model || t("seatDefault")), seat.does && t("seatDoes")+" · "+seat.does,
                 seatGuide(seat),
                 t("seatTasks")+" · "+(seat.tasks.length ? seat.tasks.map(id => "#"+id).join(" ") : t("seatNone")),
                 t(seat.launched ? "seatLaunched" : "seatOwn"), seat.scope === "machine" && t("seatMachine")]
                .filter(Boolean).join("\n");
    }
  }
  el("scope").textContent = title;
  // Studio's side panel shows the task card when it is open; the list column then keeps one status line.
  if (card && window.studioSideOpen?.()) { card = null; details = t(data.tasks.find(item => item.id === scope.key)?.status || ""); }
  if (card) el("scope-info").replaceChildren(card); else el("scope-info").textContent = details;
  el("scope-info").hidden = !details && !card;
  const query = el("search").value.trim().toLowerCase();
  const matchedRoots = new Set();
  if (studioModelTab) {
    for (const m of history.values()) {
      const root = m.chatRoot || m.id;
      if (m.from === studioModelTab || modelTargets(m.to).includes(studioModelTab) ||
          data.participants?.[root]?.includes(studioModelTab)) matchedRoots.add(root);
    }
  }
  let messages = [...history.values()].filter(m => {
    if (studioModelTab && !matchedRoots.has(m.chatRoot || m.id)) return false;
    if (scope.type === "chat" && m.from !== scope.key && m.to !== scope.key) return false;
    if (taskIds && !taskIds.has(m.task)) return false;
    return !query || [m.body, m.subject || "", "#"+m.id, m.chatRoot ? "#"+m.chatRoot : "", identity(m.from), identity(m.to)].join(" ").toLowerCase().includes(query);
  }).sort((a,b) => b.id-a.id);
  const isStudio = Boolean(window.memdexStudio);
  const groupId = m => m?.chatRoot ?? m?.id;
  const selectedGroup = groupId(history.get(selected) || thread.find(row=>row.id===selected));
  if (isStudio) {
    const groups = new Map();
    for (const m of messages) if (!groups.has(groupId(m))) groups.set(groupId(m),m);
    messages = [...groups.values()];
    // Watchdog alerts are machine-made. Studio lists them apart unless a person answered one.
    const alerts = new Set(), answered = new Set();
    for (const m of history.values()) {
      const who = (session(m.from)?.agent || m.from || "").split("@")[0];
      if (who === "watchdog") alerts.add(groupId(m));
      else if (who === "studio-user") answered.add(groupId(m));
    }
    for (const id of answered) alerts.delete(id);
    window.studioChatAlert = id => alerts.has(Number(id));
    window.studioChatAlertCount?.(messages.filter(m => alerts.has(groupId(m))).length);
    if (window.studioChatFilter) messages = messages.filter(m => window.studioChatFilter(groupId(m)));
  }
  // A search can hide the current chat. Only an explicit choice changes its reply destination.
  const needsSelection = isStudio ? selected===null : !messages.some(m=>m.id===selected);
  if (!studioNewChat && needsSelection) choose(messages[0]?.id ?? null);
  findEarlier = (scope.type !== "all" || Boolean(query) || Boolean(studioModelTab)) && !messages.length && more;
  const items = messages.map(m => {
    const gid = isStudio ? groupId(m) : m.id;
    const item = button("message", "msg-"+gid, m.id === selected || (isStudio && gid===selectedGroup), () => {
      studioNewChat=false;choose(m.id); pane("reader"); render();
      if (isStudio) document.dispatchEvent(new CustomEvent("studio-open-chat",{detail:m}));
    });
    if (isStudio) {
      item.draggable = true;
      item.dataset.chatRoot = String(gid);
      if (window.studioChatUnread?.(gid)) item.classList.add("has-unread");
    }
    const line = node("span","line");
    line.append(node("span","pair",agent(m.from)+" → "+agent(m.to)),node("time","meta",date(m.time)));
    if (isStudio) {
      line.lastChild.textContent = listDate(m.time);
      line.lastChild.title = date(m.time, true);
      item.dataset.day = daySection(m.time);
      line.firstChild.textContent = (data.participants?.[gid] || modelTargets(m.to)).map(modelName).filter(Boolean).join(" · ") || agent(m.from);
      item.append(node("strong","chat-subject",m.subject || m.body),line);
      if(m.collaboration || m.collaborationStep) item.append(node("span","chat-mode-tag",m.collaboration ? (window.studioCollaboration?.modeName(m.collaboration.mode) || m.collaboration.mode) : (window.studioCollaboration?.stageName(m.collaborationStep.stage) || m.collaborationStep.stage)));
      if (m.reply) {
        const preview=m.body.replace(/^#{1,6}\s+/gm,"").replace(/\*\*|\x60{1,3}/g,"").replace(/\s+/g," ").trim();
        item.append(node("span","preview",preview));
      }
      const badges = window.studioChatBadges?.(gid) || [];
      if (badges.length) {
        const bRow = node("span", "chat-folder-tags");
        for (const tag of badges) bRow.append(node("span", "tag chat-folder-tag", tag));
        item.append(bRow);
      }
    } else item.append(line, node("span","preview",m.body), node("span","small","#"+m.id));
    if (m.task) item.append(node("span","tag",t("task")+" #"+m.task));
    if (m.reply && !isStudio) item.append(node("span","tag","↳ #"+m.reply));
    return item;
  });
  if (isStudio) {
    // Day headings, as mail and chat lists have them; rows stay direct children for the handlers.
    let day = "";
    for (const item of [...items]) {
      if (item.dataset.day === day) continue;
      day = item.dataset.day;
      items.splice(items.indexOf(item), 0, node("h3","feed-day",t(day)));
    }
  }
  el("messages").replaceChildren(...(items.length ? items : [node("p","empty",!findEarlier && window.studioEmptyText?.() || t(findEarlier ? "loading" : history.size ? "noMatch" : "emptyMessages"))]));
  el("feed-count").textContent = messages.length;
  el("older").hidden = !more; el("older").disabled = paging;
  if (findEarlier && !paging && !el("message-workspace").hidden) void loadOlder();
}
function copyText(text, btn) {
  if (!navigator.clipboard?.writeText) return;
  const orig = btn.textContent;
  navigator.clipboard.writeText(text).then(() => {
    btn.textContent = korean ? "복사됨 ✓" : "Copied ✓";
    btn.dataset.copied = "true";
    setTimeout(() => { btn.textContent = orig; delete btn.dataset.copied; }, 1400);
  }).catch(() => {});
}
function renderInline(target, line) {
  const tokens = line.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/g);
  for (const part of tokens) {
    if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) {
      target.append(node("code", "md-inline", part.slice(1, -1)));
    } else if (part.length > 4 && part.startsWith("**") && part.endsWith("**")) {
      target.append(node("strong", "", part.slice(2, -2)));
    } else if (part) {
      target.append(document.createTextNode(part));
    }
  }
}
function renderRichBody(value) {
  const wrap = node("div", "md-body");
  let para = [], list = null, listTag = "", code = null, codeLang = "";
  function flushPara() {
    if (!para.length) return;
    const p = node("p", "md-p");
    para.forEach((line, idx) => { if (idx) p.append(document.createElement("br")); renderInline(p, line); });
    wrap.append(p); para = [];
  }
  function flushList() { if (list) { wrap.append(list); list = null; listTag = ""; } }
  function flushCode() {
    if (code === null) return;
    const card = node("div", "code-card"), head = node("div", "code-head");
    const lang = node("span", "code-lang", codeLang || "text");
    const copy = node("button", "code-copy", korean ? "복사" : "Copy");
    copy.type = "button";
    const snippet = code.join("\n");
    copy.onclick = () => copyText(snippet, copy);
    head.append(lang, copy);
    const pre = node("pre", "code-pre"), codeEl = node("code", "", snippet);
    pre.append(codeEl); card.append(head, pre); wrap.append(card);
    code = null; codeLang = "";
  }
  for (const line of String(value || "").split(/\r?\n/)) {
    const fence = line.match(/^\s*```([\w.+-]*)\s*$/);
    if (fence) {
      if (code === null) { flushPara(); flushList(); code = []; codeLang = fence[1] || ""; }
      else flushCode();
      continue;
    }
    if (code !== null) { code.push(line); continue; }
    if (!line.trim()) { flushPara(); flushList(); continue; }
    const heading = line.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      flushPara(); flushList();
      const h = node("h4", "md-h md-h" + heading[1].length);
      renderInline(h, heading[2]); wrap.append(h); continue;
    }
    const quote = line.match(/^>\s?(.*)$/);
    if (quote) {
      flushPara(); flushList();
      const bq = node("blockquote", "md-quote");
      renderInline(bq, quote[1]); wrap.append(bq); continue;
    }
    const ul = line.match(/^\s*[-*•]\s+(.+)$/), ol = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (ul || ol) {
      flushPara();
      const tag = ul ? "ul" : "ol";
      if (!list || listTag !== tag) { flushList(); list = node(tag, "md-list"); listTag = tag; }
      const li = node("li"); renderInline(li, (ul || ol)[1]); list.append(li); continue;
    }
    flushList();
    para.push(line);
  }
  flushCode(); flushPara(); flushList();
  return wrap;
}
function renderDiff(diffText) {
  const box = node("div", "diff-view");
  for (const line of String(diffText || "").split(/\r?\n/)) {
    let cls = "diff-ctx";
    if (line.startsWith("+++") || line.startsWith("---")) cls = "diff-meta";
    else if (line.startsWith("@@")) cls = "diff-hunk";
    else if (line.startsWith("+")) cls = "diff-add";
    else if (line.startsWith("-")) cls = "diff-del";
    box.append(node("div", "diff-line " + cls, line || " "));
  }
  return box;
}
function vendorOf(key) {
  const raw = (session(key)?.agent || modelName(key) || key || "").toLowerCase();
  if (raw === "studio-user") return "user";
  if (raw.includes("antigravity") || raw.includes("agy") || raw.includes("neon")) return "antigravity";
  if (raw.includes("gemini")) return "gemini";
  if (raw.includes("claude")) return "claude";
  if (raw.includes("codex") || raw.includes("gpt")) return "codex";
  if (raw.includes("deepseek") || raw.includes("dsh")) return "deepseek";
  if (raw.includes("qwen")) return "qwen";
  return "other";
}
function renderWelcome() {
  const card = node("div", "welcome-card");
  card.append(
    node("h2", "welcome-title", korean ? "새 AI 프로젝트 대화" : "Start a project conversation"),
    node("p", "welcome-sub", korean
      ? "작업에 맞는 방식을 고르고 질문하세요. 참여 AI와 역할은 입력창에서 바꿀 수 있어요."
      : "Choose a way to work, then write your request. Set participants and roles in the composer.")
  );
  const grid = node("div", "starter-grid");
  const starters = [
    {
      title: korean ? "일반 대화" : "Direct conversation",
      desc: korean ? "간단한 질문이나 파일 검토 · 선택한 AI가 한 번씩 답변" : "A question or file review · one answer per selected AI",
      mode: "direct",
      file: ":auto",
      text: korean ? "이 작업과 관련된 핵심 파일의 정확성, 잠재적 버그, 엣지케이스와 구체적인 수정안을 리뷰해 주세요." : "Review the relevant project file for correctness, edge cases, and concrete fixes.",
    },
    {
      title: korean ? "감독·분담" : "Supervisor & teammates",
      desc: korean ? "여러 작업을 나눌 때 · 계획 → 분담 작업 → 최종 정리" : "Split a problem · plan, work, integrate",
      mode: "supervisor",
      text: korean ? "다음 목표를 작업으로 나누고 각 담당자의 결과와 남은 확인 사항을 정리해 주세요.\n목표: " : "Break this goal into assignments and integrate the results and remaining checks.\nGoal: ",
    },
    {
      title: korean ? "동등 회의" : "Equal-peer roundtable",
      desc: korean ? "방향을 정할 때 · 독립 의견 → 상호 검토 → 합의와 이견 기록" : "Compare options · opinions, discussion, agreement and dissent",
      mode: "roundtable",
      text: korean ? "다음 주제에 각자 의견을 내고 서로 검토한 뒤, 합의한 점과 다른 의견을 함께 정리해 주세요.\n주제: " : "Give independent views, review each other, then record agreement and dissent.\nTopic: ",
    },
    {
      title: korean ? "작성·검토" : "Draft & review",
      desc: korean ? "결과를 다듬을 때 · 초안 → 동료 검토 → 수정 결과" : "Refine a deliverable · draft, peer review, revision",
      mode: "review",
      text: korean ? "다음 요구에 맞는 초안을 만들고 검토 의견을 반영해 한 번 수정해 주세요.\n요구 사항: " : "Draft a response to these requirements, review it, and revise once.\nRequirements: ",
    },
  ];
  for (const s of starters) {
    const b = node("button", "starter-btn"); b.type = "button";
    b.append(node("strong", "starter-title", s.title), node("span", "starter-desc", s.desc));
    b.onclick = () => document.dispatchEvent(new CustomEvent("studio-starter-prompt", { detail: s }));
    grid.append(b);
  }
  card.append(grid);
  return card;
}
function conversationOrder(messages) {
  if(!window.memdexStudio)return messages;
  const byId=new Map(messages.map(m=>[m.id,m])),groups=new Map();
  const human=m=>m?.from==="studio-user" || session(m?.from)?.agent==="studio-user";
  for(const m of messages){
    let owner=m,seen=new Set();
    while(!human(owner) && owner.reply && byId.has(owner.reply) && !seen.has(owner.id)) {seen.add(owner.id);owner=byId.get(owner.reply);}
    const key=human(owner)?owner.id:m.id;
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(m);
  }
  return [...groups].sort(([a],[b])=>a-b).flatMap(([,rows])=>rows.sort((a,b)=>a.id-b.id));
}
function reader() {
  el("thread-count").textContent = thread.length || "";
  if(window.memdexStudio){
    const subject=thread[0]?.subject || thread[0]?.body || "";
    const heading=el("reader-heading");
    heading.textContent=subject.replace(/\s+/g," ").slice(0,160) || t("thread");
    heading.title=heading.textContent;
  }
  if (!thread.length) {
    if (window.memdexStudio && (studioNewChat || !history.size) && !new URL(location.href).searchParams.has("history")) {
      el("reader").replaceChildren(renderWelcome());
      return;
    }
    el("reader").replaceChildren(node("p","empty",studioNewChat ?
      (korean ? "메시지를 보내면 여기에 대화가 표시돼요." : "Send a message to start this chat.") : t(threadStatus)));
    return;
  }
  const openContext = new Set([...el("reader").querySelectorAll("details[open]")].map(d => d.dataset.id));
  const root = thread[0];
  const isStudio = Boolean(window.memdexStudio);
  const title = isStudio ? (root.subject || root.body).replace(/\s+/g," ").slice(0,180) : agent(root.from)+" → "+agent(root.to);
  const items = isStudio ? [] : [node("h2","thread-title",title)];
  const threadSeats = new Map();
  for (const m of thread) for (const key of [m.from, m.to]) for (const seat of seatsFor(key)) threadSeats.set(seat.role, seat);
  if (threadSeats.size) {
    const strip = node("div","seat-strip");
    strip.setAttribute("aria-label", t("team"));
    strip.append(...[...threadSeats.values()].map(seat => seatChip(seat, true)));
    items.push(strip);
  }
  let turnNumber=0;
  for (const m of conversationOrder(thread)) {
    const entry = node("article","entry"+(m.id === selected ? " selected" : ""));
    entry.id = "entry-"+m.id;
    const isHuman = m.from === "studio-user" || session(m.from)?.agent === "studio-user";
    if(isHuman && isStudio){
      turnNumber++;
      entry.dataset.turn=String(turnNumber);
      entry.append(node("div","turn-label",(korean?"요청 ":"Request ")+turnNumber));
    }
    const step=m.collaborationStep;
    if(step){entry.dataset.stage=step.stage;entry.dataset.request=String(step.request);}
    entry.dataset.role = isHuman ? "user" : "assistant";
    entry.dataset.vendor = vendorOf(m.from);
    const metaBar = node("div","entry-meta");
    const whoGroup = node("div","entry-who");
    const badge = node("span","vendor-badge",isHuman ? (korean ? "나" : "You") : agent(m.from));
    badge.dataset.vendor = entry.dataset.vendor;
    whoGroup.append(badge);
    if (!isHuman) whoGroup.append(...seatsFor(m.from).map(seat => seatChip(seat, false)));
    if(step)whoGroup.append(node("span","entry-phase",`${step.position+1}. ${window.studioCollaboration?.stageName(step.stage) || step.stage}`));
    else if(!isStudio)whoGroup.append(node("span","entry-target","→ " + agent(m.to)));
    const stamp=node("time","small",date(m.time));
    stamp.title=[date(m.time,true), "#"+m.id, m.reply && t("reply")+" #"+m.reply].filter(Boolean).join(" · ");
    whoGroup.append(stamp);
    const actGroup = node("div","entry-actions");
    if (window.memdexStudio && !new URL(location.href).searchParams.has("history")) {
      const quoteBtn = node("button","entry-copy",korean ? "인용" : "Quote");
      quoteBtn.type = "button"; quoteBtn.title = korean ? "입력창에 인용" : "Quote in composer";
      quoteBtn.onclick = () => document.dispatchEvent(new CustomEvent("studio-cmd-quote",{detail:m.body}));
      actGroup.append(quoteBtn);
    }
    const copyMsg = node("button","entry-copy",korean ? "복사" : "Copy");
    copyMsg.type = "button"; copyMsg.title = korean ? "메시지 원문 복사" : "Copy message text";
    copyMsg.onclick = () => copyText(m.body, copyMsg);
    actGroup.append(copyMsg);
    metaBar.append(whoGroup, actGroup);
    entry.append(metaBar);
    const content=isStudio ? renderRichBody(m.body) : node("pre","",m.body);
    if(!isStudio)entry.append(node("h3","",identity(m.from)+" → "+identity(m.to)));
    if(step && !["synthesis","revision"].includes(step.stage)) {
      const fold=node("details","step-body");fold.dataset.id="step-"+m.id;
      fold.open=openContext.has(fold.dataset.id);
      fold.append(node("summary","",(korean?"내용 보기 · ":"Read · ")+m.body.replace(/[#*`\n]+/g," ").trim().slice(0,110)),content);entry.append(fold);
    } else entry.append(content);
    if(m.collaboration && window.studioCollaboration)entry.append(window.studioCollaboration.renderRun(m));
    if (m.context) {
      const ctx = node("details"); ctx.dataset.id = String(m.id); ctx.open = openContext.has(String(m.id));
      ctx.append(node("summary","",t("context")), node("pre","",m.context)); entry.append(ctx);
    }
    if (m.fileName) entry.append(node("p","small",(korean ? "프로젝트 파일 · " : "Project file · ")+
      (m.fileName===":auto" ? (korean ? "AI가 파일 찾기" : "AI selection") : m.fileName)));
    if (m.referenceFiles?.length) entry.append(node("p","small",(korean ? "참고 파일 · " : "Related files · ")+m.referenceFiles.join(", ")));
    if (m.fileEdit) {
      const box=node("details","file-proposal");box.dataset.id="edit-"+m.id;box.open=openContext.has(box.dataset.id) || !m.fileEdit.applied;
      box.append(node("summary","",m.fileEdit.applied ? (korean ? "파일에 적용됨" : "Applied to file") :
        (korean ? "파일 변경 제안 · 적용 전" : "Proposed file change · pending")),
        window.memdexStudio ? renderDiff(m.fileEdit.diff) : node("pre","",m.fileEdit.diff));
      const diffActions = node("div","diff-actions");
      const copyDiff = node("button","qa-button",korean ? "Diff 복사" : "Copy diff");
      copyDiff.type="button"; copyDiff.onclick=()=>copyText(m.fileEdit.diff, copyDiff);
      diffActions.append(copyDiff);
      if (!m.fileEdit.applied && window.memdexStudio && !new URL(location.href).searchParams.has("history")) {
        const apply=node("button","qa-primary diff-apply",korean ? "파일에 적용" : "Apply to file"), feedback=node("span","small");
        apply.type="button";feedback.setAttribute("role","status");
        apply.onclick=async()=>{
          apply.disabled=true;
          try {
            await window.memdexStudio.write(desktopSession,"message/apply-file",{reply:m.id});
            if (selected!==null) await readThread(selected,false);
            void refresh();
          } catch (err) {
            feedback.textContent=korean && err.message.includes("File changed since") ?
              "그동안 파일이 바뀌었어요. 현재 파일을 다시 연결해 주세요." : err.message;
            apply.disabled=false;
          }
        };
        diffActions.prepend(apply); diffActions.append(feedback);
      }
      box.append(diffActions);
      entry.append(box);
    }
    if (m.auto) modelProgress(entry, m, m.auto);
    for (const [model, state] of Object.entries(m.modelStatuses || {})) modelProgress(entry, m, state, model);
    items.push(entry);
  }
  el("reader").replaceChildren(...items);
}
const transcript = el("reader"), jumpToReply = el("new-reply");
// Measure the old layout before replacing the entries. Each window follows independently.
const atTranscriptEnd = () => transcript.scrollHeight - transcript.clientHeight - transcript.scrollTop <= 2;
let unreadReplies = 0;
function setUnreadReplies(count) {
  unreadReplies = count;
  jumpToReply.hidden = !count;
  const label = korean ? "새 답장 "+count+"개 보기" : "View "+count+" new "+(count===1 ? "reply" : "replies");
  if (count) jumpToReply.textContent = label;
  const live = el("reply-announcement");
  const announcement = count ? label : "";
  if (live.textContent !== announcement) live.textContent = announcement;
}
function scrollToLatest() {
  transcript.scrollTop = transcript.scrollHeight;
  setUnreadReplies(0);
}
function alignOpeningEntry() {
  if (openingEntry === null || !transcript.clientHeight) return;
  let entry = el("entry-"+openingEntry);
  openingEntry = null;
  if (!entry) return;
  const origin = transcript.getBoundingClientRect().top - transcript.scrollTop;
  const limit = transcript.scrollHeight - transcript.clientHeight;
  // Near the end, a clamped jump can leave the preceding message cut in half.
  // Start on the nearest whole entry that fits, scrolling only the transcript.
  while (entry.previousElementSibling) {
    const previous = entry.previousElementSibling;
    const top = entry.getBoundingClientRect().top;
    const inset = Math.min(8, Math.max(0, top - previous.getBoundingClientRect().bottom));
    const offset = top - origin - inset;
    if (offset <= limit) {transcript.scrollTop = offset; return;}
    entry = previous;
  }
  transcript.scrollTop = 0;
}
if (window.memdexStudio) {
  jumpToReply.onclick = () => {
    scrollToLatest();
    const latest = transcript.lastElementChild;
    if (latest) {latest.tabIndex = -1; latest.focus({preventScroll:true});}
  };
  transcript.addEventListener("scroll", () => {
    if (transcript.clientHeight && atTranscriptEnd()) setUnreadReplies(0);
  }, {passive:true});
}
function updateThread(messages) {
  const previous = thread;
  thread = messages;
  if (!window.memdexStudio || !previous.length || previous[0].id !== messages[0]?.id) {
    reader(); return;
  }
  const visible = transcript.clientHeight > 0;
  const following = visible && atTranscriptEnd();
  const top = transcript.getBoundingClientRect().top;
  const anchor = visible && !following && [...transcript.children].find(entry =>
    entry.id && entry.getBoundingClientRect().bottom > top);
  const oldY = anchor && anchor.getBoundingClientRect().top;
  reader();
  if (following) {scrollToLatest(); return;}
  // A waiting/error label above the reader's place can change height in the same update.
  const restored = anchor && el(anchor.id);
  if (restored) transcript.scrollTop += restored.getBoundingClientRect().top - oldY;
  const lastId = previous.at(-1).id;
  const arrived = messages.filter(m => m.id > lastId && m.reply && m.from !== "studio-user" && session(m.from)?.agent !== "studio-user").length;
  if (arrived) setUnreadReplies(unreadReplies + arrived);
}
function modelProgress(entry, m, {state,error,attempt}, model) {
  if (state === "completed") return;
  const pending = state === "running" || state === "queued";
  const label = pending ? (korean ? "답변을 기다리는 중" : "Waiting for a reply") :
    state === "truncated" ? (korean ? "응답 길이 한도에 도달했어요" : "Reply reached its length limit") :
    (korean ? "응답을 받지 못했어요" : "Could not get a reply");
  const status = node("div","model-status");
  status.dataset.pending = String(pending);
  status.dataset.state = state;
  if (korean && error?.startsWith("UNSUPPORTED_CLIENT: Gemini Code Assist"))
    error="현재 로그인한 계정에서는 Gemini Code Assist가 이 CLI를 지원하지 않아요 (UNSUPPORTED_CLIENT). 세부 모델에서 Antigravity 또는 Gemini API 모델을 선택하세요.";
  const stuck = korean && /^(.+?) could not answer\. Check /.exec(error || "");
  if (stuck) error = stuck[1]+"가 답하지 못했어요. CLI 로그인, 선택한 모델, 사용 한도를 확인하세요.";
  const text = node("p","",agent(model || m.to)+" · "+label+(error ? " — "+error : ""));
  text.setAttribute("role","status");status.append(text);
  if (["failed","interrupted"].includes(state) && window.memdexStudio && !new URL(location.href).searchParams.has("history")) {
    const retry = node("button","qa-button",korean ? "이 모델 다시 시도" : "Retry this model");
    retry.type="button";
    retry.onclick=async()=>{
      retry.disabled=true;
      try {
        await window.memdexStudio.write(desktopSession,"message/retry",{id:m.id,attempt,model});
        if (selected!==null) await readThread(selected,false);
        void refresh();
      } catch(err) {
        text.textContent=err.message; retry.disabled=false;
      }
    };
    status.append(retry);
  }
  entry.append(status);
}
async function readThread(id, scroll) {
  const generation = ++threadRequest;
  try {
    const result = await request("thread/"+id);
    if (generation !== threadRequest || selected !== id) return;
    threadStatus = "select";
    if (JSON.stringify(result.messages) !== JSON.stringify(thread)) updateThread(result.messages);
    if (scroll) {
      if (window.memdexStudio) {
        const latestQuestion = thread.findLast(m => m.from === "studio-user" || session(m.from)?.agent === "studio-user");
        openingEntry = latestQuestion?.id ?? id;
        alignOpeningEntry();
      }
      else el("entry-"+id)?.scrollIntoView({block:"nearest"});
    }
  } catch {
    if (generation === threadRequest) {threadStatus = "failure"; reader();}
  }
}
function choose(id) {
  if (selected === id) return;
  openingEntry = null;
  setUnreadReplies(0);
  selected = id; thread = []; threadStatus = id === null ? "select" : "loading"; ++threadRequest;
  reader();
  if (id !== null) void readThread(id, true);
}
function render() {
  const focused = document.activeElement?.dataset.key;
  explorer(); feed(); reader();
  document.dispatchEvent(new Event("memdex-render"));
  if (window.memdexStudio) {
    const heading = el("feed-heading");
    heading.textContent = scope.type === "all" && !studioModelTab ? t("messages") : el("scope").textContent;
    heading.title = heading.textContent;
  }
  if (focused) document.querySelector('[data-key="'+CSS.escape(focused)+'"]')?.focus({preventScroll:true});
}
async function refresh() {
  if (refreshing || paused) return;
  refreshing = true;
  try {
    const next = await request("state"); if (paused) return;
    status = "live";
    const signature = JSON.stringify(next);
    if (signature !== lastState) {
      const previous = selected;
      const overlap = next.messages.some(m => history.has(m.id));
      if (!overlap || !next.more) {history = new Map(); more = next.more;}
      for (const m of next.messages) history.set(m.id,m);
      data = next; lastState = signature; el("project").textContent = data.project;
      document.dispatchEvent(new Event("memdex-state"));
      document.title = data.project + " · Memdex"; render();
      if (selected !== null && selected === previous) void readThread(selected, false);
    } else if (selected !== null && (threadStatus === "failure" || thread.some(m=>(m.fileEdit && !m.fileEdit.applied) || [m.auto,m.collaboration,...Object.values(m.modelStatuses || {})].some(s=>["queued","running"].includes(s?.state)))))
      void readThread(selected, false);
  } catch { status = "retry"; }
  finally {refreshing = false; showStatus(); if (!paused) presence();}
}
async function loadOlder() {
  if (paging || !history.size) return;
  paging = true; el("older").disabled = true;
  const ids = [...history.keys()], oldest = ids.reduce((a,b) => Math.min(a,b));
  try {
    const page = await request("history/"+oldest);
    if (!history.has(oldest)) {findEarlier = false; return;}
    for (const m of page.messages) history.set(m.id,m);
    more = page.more && page.messages.some(m => m.id < oldest); el("feedback").textContent = ""; render();
  } catch {findEarlier = false; el("feedback").textContent = t("failure");}
  finally {paging = false; el("older").disabled = false;}
  if (findEarlier && !el("message-workspace").hidden) void loadOlder();
}
el("older").onclick = loadOlder;
el("all").onclick = () => setScope("all");
el("search").oninput = () => {feed(); reader();};
el("pause").onclick = () => {paused = !paused; showStatus(); if (!paused) void refresh();};
el("language").onclick = () => {korean = !korean; textUI(); setUnreadReplies(unreadReplies); render();};
document.querySelectorAll("[data-pane-target]").forEach(b => b.onclick = () => pane(b.dataset.paneTarget));
document.addEventListener("keydown", event => {
  if ((event.key === "/" || event.code === "Slash") && el("qa-workspace").hidden && !event.defaultPrevented &&
      !document.querySelector("dialog[open]") &&
      !event.target.closest?.("input,textarea,select,[contenteditable]:not([contenteditable=false]),.xterm") &&
      !event.ctrlKey && !event.metaKey && !event.altKey && !event.isComposing) {
    event.preventDefault(); pane("feed"); el("search").focus();
  }
});
textUI(); pane("feed"); reader(); void refresh();
if (!archive) setInterval(refresh, 2000);
