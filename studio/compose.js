"use strict";

(() => {
  if (new URL(location.href).searchParams.has("history")) return;
  const api = window.memdexStudio, tr = (en, ko) => korean ? ko : en;
  const feedPane = document.querySelector("#message-workspace .feed");
  const readerPane = document.querySelector("#message-workspace .reader");
  const narrow = matchMedia("(max-width:790px)");
  const btn = cls => { const b=node("button",cls); b.type="button"; return b; };
  const newChat = btn("compose-new");
  feedPane.querySelector(".pane-label").append(newChat);
  const readerNew=btn("compose-new reader-new");readerNew.onclick=()=>newChat.click();
  readerPane.querySelector(".pane-label").append(readerNew);

  const form = node("form","inline-compose"); form.id="chat-compose";
  const readOnlyNote=node("p","session-transcript-note");
  readOnlyNote.hidden=true;readerPane.append(readOnlyNote);
  const composeResize = node("div","compose-resize");
  composeResize.setAttribute("role","separator"); composeResize.setAttribute("aria-orientation","horizontal");
  composeResize.title = tr("Drag to resize composer · Double-click to reset","드래그해 입력 영역 높이 조절 · 더블클릭해 초기화");
  composeResize.tabIndex=0;
  composeResize.setAttribute("aria-label",tr("Composer height: arrow keys resize, Enter resets","입력 영역 높이: 방향키로 조절, Enter로 초기화"));
  const composeHKey = "memdex.studio.composeH.v1";
  function applyComposeHeight(h) {
    if (h) { form.style.height = h + "px"; form.style.maxHeight = "78%"; }
    else { form.style.removeProperty("height"); form.style.removeProperty("max-height"); }
  }
  try { const savedH = Number(localStorage.getItem(composeHKey)); if (savedH >= 120) applyComposeHeight(savedH); } catch {}
  composeResize.ondblclick = () => { applyComposeHeight(0); try { localStorage.removeItem(composeHKey); } catch {} };
  composeResize.onkeydown=e=>{
    if(e.key==="Enter"){e.preventDefault();composeResize.ondblclick();}
    if(!["ArrowUp","ArrowDown"].includes(e.key))return;
    e.preventDefault();const h=Math.max(130,Math.min(window.innerHeight*.6,form.getBoundingClientRect().height+(e.key==="ArrowUp"?24:-24)));
    applyComposeHeight(h);try{localStorage.setItem(composeHKey,String(Math.round(h)));}catch{}
  };
  composeResize.onpointerdown = e => {
    if (e.button !== 0) return;
    e.preventDefault(); composeResize.setPointerCapture(e.pointerId);
    const startY = e.clientY, startH = form.getBoundingClientRect().height;
    document.body.classList.add("resizing-row");
    const move = ev => {
      const h = Math.max(130, Math.min(Math.round(window.innerHeight * 0.72), Math.round(startH - (ev.clientY - startY))));
      applyComposeHeight(h);
    };
    const up = () => {
      document.body.classList.remove("resizing-row");
      composeResize.removeEventListener("pointermove", move); composeResize.removeEventListener("pointerup", up);
      try { localStorage.setItem(composeHKey, String(Math.round(form.getBoundingClientRect().height))); } catch {}
    };
    composeResize.addEventListener("pointermove", move); composeResize.addEventListener("pointerup", up);
  };
  document.addEventListener("studio-cmd-reset-compose", () => { applyComposeHeight(0); try { localStorage.removeItem(composeHKey); } catch {} });
  const header=node("div","compose-heading"), heading=node("strong"), reset=btn("compose-new"), shared=node("span","compose-shared");
  const aiSummary=btn("compose-ai-summary"), foldBtn=btn("compose-fold");
  let aiFolded = (() => { try { return localStorage.getItem("memdex.studio.aiFolded.v2") !== "0"; } catch { return true; } })();
  heading.id="compose-heading"; form.setAttribute("aria-labelledby",heading.id);
  header.append(heading,aiSummary,shared,foldBtn,reset);
  function syncFold() {
    field.hidden = (!direct && !!parent && !!dest && !notice.textContent) || aiFolded;
    foldBtn.textContent = tr("AI settings", "AI 설정");
    foldBtn.setAttribute("aria-expanded", String(!aiFolded));
    const summaryText = direct
      ? members().map(id => modelName(id) + (variants()[id] ? " (" + variants()[id] + ")" : "")).join(" · ") || tr("Select AI", "AI 선택")
      : (dest ? recipientLabel(dest) : "");
    aiSummary.textContent = team.mode==="direct" || !direct ? summaryText : window.studioCollaboration.modeName(team.mode)+" · "+summaryText;
    aiSummary.hidden = !summaryText;
    foldBtn.hidden=Boolean(summaryText);
    aiSummary.setAttribute("aria-expanded",String(!aiFolded));
    aiSummary.setAttribute("aria-controls","studio-participants");
    aiSummary.setAttribute("aria-label",tr("AI settings","참여 AI 설정")+" · "+aiSummary.textContent);
    aiSummary.title = tr("Click to expand/collapse AI selector · Right-click for model details", "클릭해 AI 선택창 펼치기/접기 · 우클릭으로 세부 모델 설정");
    syncTeam();
  }
  foldBtn.onclick = aiSummary.onclick = () => {
    aiFolded = !aiFolded;
    try { localStorage.setItem("memdex.studio.aiFolded.v2", aiFolded ? "1" : "0"); } catch {}
    syncFold();
  };
  aiSummary.oncontextmenu = e => { e.preventDefault(); if (direct && members().length) openVariantPicker(members()[0]); };
  const field=node("fieldset","compose-choices"), legend=node("legend","compose-sr"), families=node("div","compose-families");
  field.id="studio-participants";
  const squadBar=node("div","squad-bar");
  const changeMode=btn("compose-switch"), choices=node("div","compose-rows"), search=node("input","qa-search");
  search.type="search"; const targets=node("div","compose-targets"); targets.append(search,choices);
  const info=node("p","compose-info"), reload=btn("compose-switch");
  field.append(legend,families,squadBar,targets,info,reload);
  const box=node("div","compose-box"), body=node("textarea"), send=node("button","qa-primary"), foot=node("div","compose-actions");
  body.id="compose-body"; body.rows=2; body.maxLength=12000; body.required=true;
  const keys=node("span","compose-keys");keys.id="compose-keys";body.setAttribute("aria-describedby",keys.id);
  const attach=btn("compose-switch"), fileStatus=node("span","compose-file"), detach=btn("compose-switch");
  attach.id="compose-file";attach.setAttribute("aria-haspopup","dialog");fileStatus.setAttribute("role","status");
  let attached="",skipFolder=false;
  function mentionsFolder() {
    const folder=(data.checkout || "").replaceAll("\\","/").replace(/\/+$/,"");
    if(folder.length<3)return false;
    const pattern=new RegExp("(?:^|[\\s`'\"(\\[<])"+RegExp.escape(folder)+"/?(?=$|[\\s`'\")\\]>]|[.,;!?](?:\\s|$))","i");
    return pattern.test(body.value.replaceAll("\\","/"));
  }
  function linkedFolder(){
    if(!parent || !direct)return false;
    const lookup=id=>thread.find(m=>m.id===id) || history.get(id);
    let previous=lookup(parent.id);
    if(previous && !modelTargets(previous.to).length)previous=lookup(previous.reply);
    return Boolean(previous?.fileCheckout && previous.fileCheckout.toLowerCase()===data.checkout?.toLowerCase()
      && JSON.stringify(modelTargets(previous.to).slice().sort())===JSON.stringify(members().slice().sort()));
  }
  function sharedFile(){
    if(team.mode!=="direct")return attached;
    if(attached || skipFolder)return attached;
    if(mentionsFolder())return ":project";
    return linkedFolder() ? ":linked" : "";
  }
  const charCount=node("span","compose-count");
  const quickSlash=btn("compose-switch compose-quick"), quickModel=btn("compose-switch compose-quick");
  quickSlash.onclick=()=>document.dispatchEvent(new Event("studio-cmd-slash-menu"));
  quickModel.onclick=()=>document.dispatchEvent(new Event("studio-cmd-model-details"));
  const mentionBox=node("div","mention-popover");mentionBox.hidden=true;mentionBox.setAttribute("role","listbox");
  send.type="submit";send.id="compose-send";foot.append(attach,quickSlash,quickModel,fileStatus,detach,charCount,keys,send);box.append(mentionBox,body,foot);
  const notice=node("p","compose-error");notice.setAttribute("role","alert");
  const teamRow=node("div","compose-team"), modeLabel=node("label"), modeCaption=node("span"), modeSelect=node("select");
  const leadLabel=node("label"), leadCaption=node("span"), leadSelect=node("select"), teamHint=node("p","team-hint");
  modeSelect.id="compose-collaboration";modeLabel.htmlFor=modeSelect.id;leadSelect.id="compose-lead";leadLabel.htmlFor=leadSelect.id;
  teamHint.id="compose-team-hint";modeSelect.setAttribute("aria-describedby",teamHint.id);
  modeLabel.className="compose-mode-label";
  modeLabel.append(modeCaption,modeSelect);leadLabel.append(leadCaption,leadSelect);teamRow.append(leadLabel,teamHint);
  teamRow.prepend(modeLabel);
  foot.insertBefore(aiSummary,attach);foot.insertBefore(foldBtn,attach);
  let team={mode:"direct",lead:""}, modeCatalog=[];
  function syncTeam() {
    teamRow.hidden=!direct || aiFolded;modeLabel.hidden=!direct;
    const selected=members();
    if(!selected.includes(team.lead))team.lead=selected[0] || "";
    if(modeSelect.value!==team.mode)modeSelect.value=team.mode;
    modeCaption.textContent=tr("Mode","협업 방식");
    modeSelect.setAttribute("aria-label",tr("Collaboration mode for the next message","다음 메시지의 협업 방식"));
    leadCaption.textContent=team.mode==="roundtable"?tr("Recorder","기록자"):team.mode==="review"?tr("Author","작성자"):tr("Supervisor","감독");
    leadSelect.setAttribute("aria-label",leadCaption.textContent);
    leadLabel.hidden=team.mode==="direct";
    if(JSON.stringify([...leadSelect.options].map(o=>[o.value,o.textContent]))!==JSON.stringify(selected.map(id=>[id,modelName(id)])))
      leadSelect.replaceChildren(...selected.map(id=>{const o=node("option","",modelName(id));o.value=id;return o;}));
    leadSelect.value=team.lead;
    modeSelect.disabled=leadSelect.disabled=busy || changing;
    for(const o of modeSelect.options)o.textContent=window.studioCollaboration.modeName(o.value);
    const spec=modeCatalog.find(m=>m.id===team.mode);
    const calls=team.mode==="direct"?selected.length:team.mode==="roundtable"?selected.length*2+1:selected.length+1;
    modeSelect.title=team.mode==="direct"?tr("Each selected AI answers once","선택한 AI가 한 번씩 답변"):leadCaption.textContent+": "+modelName(team.lead)+" · "+tr(`${calls} calls`,`${calls}회 호출`);
    teamHint.textContent=team.mode==="direct" ? tr("Each selected AI answers once.","선택한 AI가 한 번씩 답해요.") :
      selected.length<2 || selected.length>3 ? tr("Select 2–3 AI in AI settings.","참여 AI 설정에서 AI를 2~3개 선택하세요.") :
      (spec?.[korean?"summaryKo":"summary"] || "")+" · "+tr(`${calls} calls, one pass`,`${calls}회 호출 · 한 번 진행`);
    teamHint.dataset.invalid=String(team.mode!=="direct" && (selected.length<2 || selected.length>3));
  }
  for(const id of Object.keys(window.studioCollaboration.labels)){const o=node("option","",window.studioCollaboration.modeName(id));o.value=id;modeSelect.append(o);}
  modeSelect.onchange=()=>{team.mode=modeSelect.value;syncFold();remember();controls();};
  leadSelect.onchange=()=>{team.lead=leadSelect.value;remember();};
  void api.read(api.token,"collaboration/modes").then(rows=>{modeCatalog=rows;syncTeam();}).catch(()=>{});
  form.append(composeResize,header,field,teamRow,box,notice);feedPane.append(form);

  let rows=[], dest=null, family="", direct=true, parent=null, fetching=false, busy=false, composing=false;
  let unavailable=false, loadId=0, storageKey="", drafts={}, preferred="model:claude", request=null;
  let preferredTask=null, wanted=null, wantedTask=null;
  let catalogSignature="";
  let newMembers=["model:claude"], changing=false, displayedMembers="";
  let mainDraft=null;
  function members() {
    if (!parent) return newMembers;
    return data.participants?.[parent.root] ?? modelTargets(parent.to);
  }
  let newVariants={}, shownVariants="";
  const variants=()=>parent ? (data.chatModels?.[parent.root] || {}) : newVariants;
  const selectedVariants=()=>Object.fromEntries(members().filter(id=>variants()[id]).map(id=>[id,variants()[id]]));
  const draftKey=()=>String(parent?.root || studioModelTab || 0);
  const groupName=agentName=>{
    const name=agentName.toLowerCase().split("@")[0].split("/")[0];
    return ({codex:"Codex",gpt:"Codex",claude:"Claude",dsh:"DeepSeek",deepseek:"DeepSeek",qwen:"Qwen",gemini:"Gemini",antigravity:"Antigravity",agy:"Antigravity"})[name.split("-")[0]] || name;
  };
  function remember() {
    if (!storageKey) return;
    const id=draftKey();
    if (body.value || request || attached || team.mode!=="direct") drafts[id]={text:body.value,to:dest?.id || wanted,task:dest?.task ?? wantedTask,direct,family,request,attached,skipFolder,team:{...team}};
    else delete drafts[id];
    const main=studioModelTab && mainDraft;
    try {sessionStorage.setItem(storageKey,JSON.stringify({drafts,parent:main?main.parent:parent,preferred,preferredTask,
      newMembers:main?main.members:newMembers,newVariants:main?main.variants:newVariants}));} catch {}
  }
  function recipientLabel(row) {
    return [row.label || row.agent,row.task ? "#"+row.task+" "+row.title : ""].filter(Boolean).join(" · ");
  }
  function context(m) {
    if (!m) return null;
    const human = key => key==="studio-user" || session(key)?.agent==="studio-user";
    const to=human(m.from) ? m.to : human(m.to) ? m.from : null;
    return to ? {root:m.chatRoot || m.id,id:m.id,to,task:m.task ?? null} : null;
  }
  function controls() {
    syncTeam();
    const running=parent && thread.some(m=>["queued","running"].includes(m.collaboration?.state));
    send.disabled=!storageKey || busy || fetching || !dest || changing || running || (direct && (!members().length || (team.mode!=="direct" && (members().length<2 || members().length>3)))) || !body.value.trim();
    send.title=running?tr("Wait for the team or stop it first.","협업이 끝나거나 중지한 뒤 이어서 보내세요."):"";
    field.disabled=busy || fetching || changing;body.readOnly=busy;newChat.disabled=busy;reset.disabled=busy;
    attach.hidden=!direct;attach.disabled=busy || !members().length;
    quickSlash.hidden=!direct;quickSlash.disabled=busy;
    quickModel.hidden=!direct;quickModel.disabled=busy || !members().length;
    const file=sharedFile();
    detach.hidden=fileStatus.hidden=!direct || !file;detach.disabled=busy;
    const fileLabel=[":project",":linked"].includes(file) ? tr("AI will read related project files","AI가 관련 프로젝트 파일을 읽어요") :
      file===":auto" ? tr("AI picks a file","AI가 파일 찾기") : file;
    if(fileStatus.textContent!==fileLabel)fileStatus.textContent=fileLabel;
    const len=body.value.length;
    charCount.textContent=len ? len.toLocaleString()+" / 12,000" : "";
    charCount.hidden=!len;
    const calls=team.mode==="roundtable"?members().length*2+1:members().length+1;
    send.textContent=busy ? tr("Sending…","전송 중…") : direct && team.mode!=="direct" ? tr(`Run · ${calls} calls`,`실행 · ${calls}회`) : tr("Send","보내기");
  }
  function labels() {
    newChat.textContent=tr("+ New chat","+ 새 대화");reset.textContent=tr("New chat","새 대화");
    readerNew.textContent=newChat.textContent;readerNew.disabled=busy;
    newChat.setAttribute("aria-controls",form.id);reset.hidden=!parent;
    const name=parent ? (direct ? members().map(modelName).join(" · ") : agent(parent.to)) : "";
    heading.textContent=parent ? tr("Continue chat","이어서 대화") : tr("New chat","새 대화");
    if (parent) heading.title=tr("Conversation #","대화 #")+parent.root;else heading.removeAttribute("title");
    shared.textContent=tr("Shared with project","프로젝트 공유");
    legend.textContent=direct ? tr("Participating AI","참여 AI") : tr("Session inbox","세션 수신함");
    legend.className=direct ? "compose-legend" : "compose-sr";
    body.setAttribute("aria-label",parent ? heading.textContent : tr("Project message","프로젝트 메시지"));
    body.placeholder=parent ? tr("Continue this chat…","이 대화에 이어서 입력하세요…") : tr("Write a project message…","프로젝트에 보낼 메시지를 입력하세요…");
    keys.textContent=tr("Shift+Enter for a new line","Shift+Enter 줄바꿈");
    attach.textContent=tr("@ File","@ 파일");attach.title=tr("Attach a project file (@)","프로젝트 파일 첨부 (@)");
    quickSlash.textContent=tr("/ Templates","/ 템플릿");quickSlash.title=tr("Insert prompt template (Ctrl+/)","프롬프트 템플릿 삽입 (Ctrl+/)");
    quickModel.textContent=tr("⚙ Models","⚙ 세부 모델");quickModel.title=tr("Switch Gemini 4 Neon / model variants (Ctrl+M)","Gemini 4 Neon 등 세부 모델 선택 (Ctrl+M)");
    detach.textContent=tr("Remove","해제");
    search.placeholder=tr("Find a session or task","세션 또는 작업 검색");search.setAttribute("aria-label",search.placeholder);
    reload.textContent=tr("Refresh recipients","받는 AI 새로고침");changeMode.textContent=direct ? tr("Session inbox","세션 수신함") : tr("AI models","모델 선택");
    variantButton.textContent=tr("Model details","세부 모델");
    controls();
  }
  function chooseDest(row) {
    dest=row;wanted=row?.id || null;wantedTask=row?.task ?? null;
    if (row) {family=groupName(row.agent);direct=Boolean(row.direct);}
  }
  let userClearedMembers = false;
  function defaultDirectModel() {
    const directRows = rows.filter(r => r.direct);
    if (preferred && directRows.some(r => r.id === preferred)) return preferred;
    if (directRows.some(r => r.id === "model:antigravity")) return "model:antigravity";
    if (directRows.some(r => r.id === "model:claude")) return "model:claude";
    if (directRows.length) return directRows[0].id;
    return modelName(preferred) ? preferred : "model:antigravity";
  }
  async function setMembers(nextList) {
    if (changing || busy) return;
    const previous=members(), root=parent?.root;
    const next=[...new Set(nextList)].sort();
    userClearedMembers = !root && next.length === 0;
    notice.textContent="";
    if (!root) newMembers=next;
    else {
      changing=true;controls();
      try {
        const saved=await api.write(api.token,"message/participants",{root,expected:previous,models:next});
        (data.participants ||= {})[root]=saved;
      } catch {
        notice.textContent=tr("Could not update participants. Check the current selection and try again.",
          "참여 AI를 변경하지 못했어요. 현재 선택을 확인하고 다시 시도하세요.");
      } finally {changing=false;void refresh();}
    }
    resolveTarget();remember();renderTargets();
  }
  async function toggleMember(id) {
    const previous=members();
    const next=previous.includes(id) ? previous.filter(v=>v!==id) : [...previous,id];
    await setMembers(next);
  }
  const squadsKey = "memdex.studio.squads.v1";
  let savedSquads = (() => { try { return JSON.parse(localStorage.getItem(squadsKey)) || []; } catch { return []; } })();
  function persistSquads() { try { localStorage.setItem(squadsKey, JSON.stringify(savedSquads)); } catch {} }
  const squadDlg = node("dialog", "model-dialog");
  const sqForm = node("form"), sqTitle = node("h2"), sqNameRow = node("label"), sqNameCap = node("span"), sqName = node("input");
  sqName.id = "squad-name"; sqName.maxLength = 40; sqName.required = true; sqNameRow.htmlFor = sqName.id;
  sqNameRow.append(sqNameCap, sqName);
  const sqModelsBox = node("div", "squad-check-grid");
  const sqActions = node("div", "model-actions"), sqCancel = btn("qa-button"), sqSave = node("button", "qa-primary");
  sqSave.type = "submit"; sqActions.append(sqCancel, sqSave);
  sqForm.append(sqTitle, sqNameRow, sqModelsBox, sqActions); squadDlg.append(sqForm); document.body.append(squadDlg);
  window.studioIDE?.makeDialogInteractive(squadDlg, sqTitle);
  let sqEditIdx = -1, sqDraftModels = new Set();
  function openSquadDialog(idx = -1, seedModels = null) {
    sqEditIdx = idx;
    const existing = idx >= 0 ? savedSquads[idx] : null;
    const base = seedModels || existing?.models || members();
    sqDraftModels = new Set(base);
    sqTitle.textContent = existing ? tr("Edit AI group", "AI 그룹 편집") : tr("Save custom AI group", "새 AI 그룹 만들기");
    sqNameCap.textContent = tr("Group name", "그룹 이름");
    sqName.placeholder = tr("e.g. Deep Research Team", "예: 딥 리서치 팀");
    sqName.value = existing ? existing.name : base.map(modelName).filter(Boolean).join(" + ").slice(0, 36);
    sqCancel.textContent = tr("Cancel", "취소");
    sqSave.textContent = existing ? tr("Save group", "저장") : tr("Create group", "그룹 만들기");
    const directRows = rows.filter(r => r.direct);
    sqModelsBox.replaceChildren(...directRows.map(r => {
      const lbl = node("label", "skills-check");
      const chk = node("input"); chk.type = "checkbox"; chk.checked = sqDraftModels.has(r.id);
      chk.onchange = () => { if (chk.checked) sqDraftModels.add(r.id); else sqDraftModels.delete(r.id); };
      lbl.append(chk, node("span", "", modelName(r.id) || r.agent));
      return lbl;
    }));
    if (!squadDlg.open) squadDlg.showModal(); sqName.focus(); sqName.select();
  }
  sqCancel.onclick = () => squadDlg.close();
  squadDlg.addEventListener("click", e => {
    if (e.target === squadDlg) {
      const r = squadDlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) squadDlg.close();
    }
  });
  sqForm.onsubmit = e => {
    e.preventDefault();
    const name = sqName.value.trim();
    const list = [...sqDraftModels].sort();
    if (!name || !list.length) return;
    if (sqEditIdx >= 0 && savedSquads[sqEditIdx]) {
      savedSquads[sqEditIdx] = { name, models: list };
    } else {
      savedSquads.push({ name, models: list });
    }
    persistSquads(); renderSquads(); squadDlg.close();
    window.studioIDE?.toast(tr("Saved AI group: ", "AI 그룹 저장됨 · ") + name);
  };
  let draggedAiId = "";
  function renderSquads() {
    if (!direct) { squadBar.hidden = true; return; }
    const validIds = new Set(rows.filter(r => r.direct).map(r => r.id));
    const currentKey = JSON.stringify(members().slice().sort());
    const items = savedSquads.map((sq, idx) => {
      const valid = sq.models.filter(m => validIds.has(m));
      if (!valid.length) return null;
      const b = btn("squad-pill");
      b.textContent = sq.name;
      b.title = valid.map(modelName).join(" + ") + " (" + tr("Drop AI chip to add · Right-click to edit", "AI 칩을 드래그해 추가 · 우클릭으로 편집") + ")";
      b.setAttribute("aria-pressed", String(JSON.stringify(valid.slice().sort()) === currentKey));
      b.onclick = () => void setMembers(valid);
      b.ondragover = ev => { if (draggedAiId) { ev.preventDefault(); b.classList.add("drop-target"); } };
      b.ondragleave = () => b.classList.remove("drop-target");
      b.ondrop = ev => {
        b.classList.remove("drop-target");
        const ai = ev.dataTransfer?.getData("application/x-memdex-ai") || draggedAiId;
        if (!ai || !validIds.has(ai)) return;
        ev.preventDefault();
        if (!sq.models.includes(ai)) {
          sq.models = [...sq.models, ai].sort();
          persistSquads(); renderSquads();
          window.studioIDE?.toast(modelName(ai) + tr(" added to ", " → ") + sq.name);
        }
      };
      b.oncontextmenu = e => {
        e.preventDefault();
        window.studioIDE?.openContextMenu(e.clientX, e.clientY, [
          { label: tr("Apply group", "그룹 적용"), run: () => void setMembers(valid) },
          { label: tr("Edit / rename group…", "그룹 이름·구성 편집…"), run: () => openSquadDialog(idx) },
          members().length ? { label: tr("Replace with current AI selection", "현재 선택된 AI로 덮어쓰기"), run: () => { sq.models = members().slice().sort(); persistSquads(); renderSquads(); window.studioIDE?.toast(tr("Group updated ✓", "AI 그룹 업데이트됨 ✓")); } } : null,
          { type: "sep" },
          { label: tr("Delete group", "그룹 삭제"), danger: true, run: () => { savedSquads.splice(idx, 1); persistSquads(); renderSquads(); } },
        ]);
      };
      return b;
    }).filter(Boolean);
    if (members().length >= 1) {
      const saveBtn = btn("squad-save");
      saveBtn.textContent = tr("+ New AI group", "+ AI 그룹 묶기");
      saveBtn.onclick = () => openSquadDialog(-1);
      saveBtn.ondragover = ev => { if (draggedAiId) { ev.preventDefault(); saveBtn.classList.add("drop-target"); } };
      saveBtn.ondragleave = () => saveBtn.classList.remove("drop-target");
      saveBtn.ondrop = ev => {
        saveBtn.classList.remove("drop-target");
        const ai = ev.dataTransfer?.getData("application/x-memdex-ai") || draggedAiId;
        if (!ai) return;
        ev.preventDefault();
        openSquadDialog(-1, [...new Set([...members(), ai])]);
      };
      items.push(saveBtn);
    }
    squadBar.hidden = !items.length;
    squadBar.replaceChildren(...items);
  }
  async function openCustomEditor(ai) {
    try {
      const saved = await api.read(api.token, "model/connection/" + ai);
      if (!saved) return;
      openEditor(false);
      editingCustomId = ai;
      connection.input.value = saved.provider; selectConnection();
      connection.input.disabled = true;
      display.input.value = saved.name; modelId.input.value = saved.model; endpoint.input.value = saved.base || "";
      secret.input.required = false;
      title.textContent = tr("Edit custom model", "커스텀 모델 편집");
      save.textContent = tr("Save changes", "변경 저장");
      display.input.focus();
    } catch { notice.textContent = tr("Could not open model settings.", "모델 설정을 열지 못했어요."); }
  }
  async function deleteCustomModel(ai) {
    try {
      await api.write(api.token, "model/remove", { id: ai });
      delete (data.customModels || {})[ai];
      data.modelTabs = (data.modelTabs || []).filter(t => t !== ai);
      if (members().includes(ai)) await setMembers(members().filter(m => m !== ai));
      await load(); void refresh();
      el("feedback").textContent = tr("Custom model removed.", "커스텀 모델을 삭제했어요.");
    } catch (err) { notice.textContent = String(err.message || err); }
  }
  async function openApiFor(ai) {
    try {
      const saved = builtinApi[ai] ? null : await api.read(api.token, "model/connection/" + ai);
      if (saved) { await openCustomEditor(ai); secret.input.focus(); return; }
      if (!builtinApi[ai]) return;
      openEditor(!parent);
      if (parent) replaceParticipant = ai;
      connection.input.value = builtinApi[ai]; selectConnection();
      modelId.input.focus();
    } catch { notice.textContent = tr("Could not open API settings.", "API 설정을 열지 못했어요."); }
  }
  function openAiContextMenu(e, id) {
    e.preventDefault(); e.stopPropagation();
    const isCustom = id.startsWith("model:custom-");
    const active = members().includes(id);
    const pinned = (data.modelTabs || []).includes(id);
    const curVariant = variants()[id] || "";
    const items = [
      { label: tr("Model details / switch variant…", "세부 모델 변경…"), hint: curVariant || tr("default", "기본값"),
        run: async () => { if (!active) await toggleMember(id); openVariantPicker(id); } },
      { label: tr("Solo this AI", "이 AI만 단독 참여"), disabled: active && members().length === 1,
        run: () => void setMembers([id]) },
      { label: active ? tr("Remove from chat", "대화에서 제외") : tr("Add to chat", "대화에 참여 추가"),
        run: () => void toggleMember(id) },
      { type: "sep" },
      (builtinApi[id] || isCustom) ? { label: isCustom ? tr("Edit model / API key…", "모델·API 키 편집…") : tr("Connect with API key…", "API 키로 연결…"),
        run: () => void (isCustom ? openCustomEditor(id) : openApiFor(id)) } : null,
      { label: pinned ? tr("Hide top tab", "상단 탭 숨기기") : tr("Pin to top tabs", "상단 탭에 고정"),
        run: async () => { data.modelTabs = await api.write(api.token, "model/tab", { ai: id, visible: !pinned }); void refresh(); } },
      { label: tr("Copy model ID", "모델 ID 복사"), hint: curVariant || id,
        run: () => window.studioIDE?.copy(curVariant || id) },
    ];
    if (isCustom) {
      items.push({ type: "sep" }, { label: tr("Delete custom model", "커스텀 모델 삭제"), danger: true, run: () => void deleteCustomModel(id) });
    }
    window.studioIDE?.openContextMenu(e.clientX, e.clientY, items);
  }
  function renderTargets() {
    const original=document.activeElement, focus=original?.dataset.family || original?.dataset.target;
    displayedMembers=JSON.stringify(members());shownVariants=JSON.stringify(selectedVariants());
    const available=rows.filter(row=>Boolean(row.direct)===direct);
    const names=direct ? available.map(row=>row.id).sort((a,b)=>modelName(a)?.localeCompare(modelName(b)) || 0)
      : [...new Set(available.map(row=>groupName(row.agent)))].sort((a,b)=>a.localeCompare(b));
    const peers=available.filter(row=>groupName(row.agent)===family);
    const query=search.value.trim().toLocaleLowerCase();
    const matched=peers.filter(row=>[row.agent,recipientLabel(row),row.id].join(" ").toLocaleLowerCase().includes(query));
    families.replaceChildren(...names.map(name=>{
      const b=btn("compose-chip");
      const labelText = direct ? modelName(name) || available.find(row=>row.id===name)?.agent : name;
      if (direct) b.dataset.vendor = vendorOf(name);
      b.append(node("span","chip-name",labelText));
      b.dataset.family=name;
      const model=direct && available.find(row=>row.id===name);
      const isMember = model && members().includes(model.id);
      if(isMember && variants()[model.id]){
        const vTag = node("small","variant-chip-id",variants()[model.id]);
        vTag.title = tr("Click to change model variant","클릭해 세부 모델 변경");
        vTag.onclick = ev => { ev.stopPropagation(); openVariantPicker(model.id); };
        b.append(vTag);
      }
      if(isMember){
        const gear=node("span","chip-gear","⚙");
        gear.title=tr("Configure model details","세부 모델 설정");
        gear.onclick=ev=>{ev.stopPropagation();openVariantPicker(model.id);};
        b.append(gear);
      }
      if(model){
        b.draggable = true;
        b.ondragstart = ev => { draggedAiId = model.id; ev.dataTransfer?.setData("application/x-memdex-ai", model.id); b.classList.add("dragging"); };
        b.ondragend = () => { draggedAiId = ""; b.classList.remove("dragging"); };
        b.ondragover = ev => { if (draggedAiId && draggedAiId !== model.id) { ev.preventDefault(); b.classList.add("drop-target"); } };
        b.ondragleave = () => b.classList.remove("drop-target");
        b.ondrop = ev => {
          b.classList.remove("drop-target");
          const src = ev.dataTransfer?.getData("application/x-memdex-ai") || draggedAiId;
          if (!src || src === model.id) return;
          ev.preventDefault();
          openSquadDialog(-1, [src, model.id]);
        };
        b.title=tr("Click to toggle · Drag onto another AI or group to bundle · Right-click for options","클릭해 참여 전환 · 다른 AI나 그룹에 드래그해 묶기 · 우클릭으로 세부 설정");
        b.oncontextmenu=ev=>openAiContextMenu(ev, model.id);
      }
      b.setAttribute("aria-pressed",String(model ? isMember : family===name));
      b.onclick=()=>{
        if(model){void toggleMember(model.id);return;}
        const same=available.filter(row=>groupName(row.agent)===name);
        family=name;chooseDest(same.length===1 ? same[0] : null);search.value="";notice.textContent="";
        remember();renderTargets();if(dest)body.focus();
      };return b;
    }));
    changeMode.hidden=!!parent || !rows.some(row=>Boolean(row.direct)!==direct);families.append(changeMode);
    variantButton.hidden=!direct || !members().length;addModel.hidden=!direct;families.append(variantButton,addModel);
    renderSquads();
    search.hidden=peers.length<5;targets.hidden=!!parent || peers.length<2;
    choices.replaceChildren(...matched.map(row=>{
      const b=btn("compose-row");b.dataset.target=row.id;b.setAttribute("aria-pressed",String(dest?.id===row.id));
      b.append(node("strong","",recipientLabel(row)),node("span","",row.id.startsWith("route:") ? row.agent+" · "+row.id.slice(-8) : row.id));
      b.onclick=()=>{chooseDest(row);notice.textContent="";remember();renderTargets();body.focus();};return b;
    }));
    families.hidden=!!parent && !direct;
    let hint="";
    if(fetching)hint=tr("Loading recipients…","받는 AI를 불러오는 중…");
    else if(unavailable)hint=tr("Could not load recipients.","받는 AI를 불러오지 못했어요.");
    else if(direct && !members().length)hint=tr("Choose an AI to send your next message.","다음 메시지를 보낼 AI를 선택하세요.");
    else if(direct)hint=tr("Selected AI reply next. Right-click any AI chip for details, solo mode, or edit.","선택한 AI가 답해요. AI 칩을 우클릭하면 세부 모델·단독 참여·편집 메뉴가 열려요.");
    else if(parent && !dest)hint=tr("This recipient is unavailable.","원래 받는 AI를 사용할 수 없어요.");
    else if(!direct && !available.length)hint=tr("No session inbox registered in this project.","이 프로젝트에 등록된 세션 수신함이 없어요.");
    else if(!dest && wanted)hint=tr("The previous recipient is unavailable. Choose a recipient.","이전에 선택한 수신함을 사용할 수 없어요. 받는 AI를 선택하세요.");
    else if(!direct && family && !matched.length)hint=tr("No matching session.","일치하는 세션이 없어요.");
    else if(!direct && dest)hint=recipientLabel(dest);
    info.textContent=hint;info.hidden=!hint;
    reload.hidden=!(unavailable || (!direct && !dest) || notice.textContent);
    labels();
    syncFold();
    if(focus && !original.isConnected) field.querySelector((original.dataset.family ? "[data-family=" : "[data-target=")+'"'+CSS.escape(focus)+'"]')?.focus({preventScroll:true});
  }
  const addModel=btn("compose-switch"), dialog=node("dialog","model-dialog");
  const editor=node("form"), title=node("h2"), fields=node("fieldset"), rowActions=node("div","model-actions");
  const cancel=btn("qa-button"), save=node("button","qa-primary"), error=node("p","compose-error");
  title.id="model-dialog-title";dialog.setAttribute("aria-labelledby",title.id);error.setAttribute("role","alert");
  save.type="submit";save.id="custom-save";rowActions.append(cancel,save);
  function inputRow(id,tag) {
    const row=node("label"), caption=node("span"), input=node(tag);
    input.id=id;row.htmlFor=id;input.required=true;row.append(caption,input);fields.append(row);
    return {row,caption,input};
  }
  const display=inputRow("custom-name","input"), connection=inputRow("custom-provider","select"),
        modelId=inputRow("custom-id","input"), endpoint=inputRow("custom-base","input"), secret=inputRow("custom-key","input");
  secret.input.type="password";secret.input.autocomplete="new-password";secret.input.spellcheck=false;secret.input.maxLength=8192;
  const apiPresets={
    "gemini-api":["Gemini API","https://generativelanguage.googleapis.com/v1"],
    "antigravity-api":["Antigravity Agent API","https://generativelanguage.googleapis.com/v1beta"],
    "claude-api":["Claude API","https://api.anthropic.com/v1"],"openai-api":["OpenAI API","https://api.openai.com/v1"],
    "qwen-api":["Qwen API",""],"deepseek-api":["DeepSeek API","https://api.deepseek.com"]
  };
  display.input.maxLength=48;modelId.input.maxLength=160;endpoint.input.type="url";endpoint.input.maxLength=1024;
  const keyTip=node("p","model-help");
  fields.append(keyTip);editor.append(title,fields,error,rowActions);dialog.append(editor);document.body.append(dialog);
  function editorLabels() {
    addModel.textContent=tr("+ Add model","+ 모델 추가");title.textContent=tr("Add a project model","프로젝트 모델 추가");
    display.caption.textContent=tr("Display name","표시 이름");connection.caption.textContent=tr("Connection","연결 방식");
    modelId.caption.textContent=tr("Model ID","모델 ID");endpoint.caption.textContent=tr("API base URL","API 기본 URL");
    secret.caption.textContent=tr("API key","API 키");
    cancel.textContent=tr("Cancel","취소");save.textContent=registerTab ? tr("Add tab","탭 추가") : tr("Add and select","추가하고 참여");
    if(!connection.input.options.length) {
      for(const [value,label] of [["antigravity","Antigravity CLI (Gemini)"],["gemini","Gemini CLI"],...Object.entries(apiPresets).map(([key,[name]])=>[key,name]),["ollama","Ollama"],["compatible","Chat Completions API"],["qwen-code","Qwen Code"],["codex","Codex CLI"],["claude","Claude CLI"],["deepseek","DeepSeek Harness"]]) {
        const option=node("option","",label);option.value=value;connection.input.append(option);
      }
    }
    const provider=connection.input.value, remote=provider==="compatible" || Object.hasOwn(apiPresets,provider);
    modelId.input.placeholder=({ollama:"qwen2.5:latest",claude:"sonnet",deepseek:"deepseek-flash",
      "gemini-api":"gemini-4-neon","antigravity-api":"gemini-4-neon:high",antigravity:"gemini-4-neon",gemini:"gemini-4-neon"})[provider] || tr("Provider model ID","공급자가 지정한 모델 ID");
    endpoint.row.hidden=!remote;endpoint.input.required=remote;endpoint.input.disabled=!remote;
    endpoint.input.placeholder=provider==="qwen-api" ? tr("Paste your Model Studio workspace URL","Model Studio 워크스페이스의 기본 URL") : "http://localhost:1234/v1";
    secret.row.hidden=!remote;secret.input.disabled=!remote;secret.input.required=remote && provider!=="compatible";
    if(remote)keyTip.textContent=(provider==="qwen-api" ? tr("Use the base URL for your key’s region, ending in /compatible-mode/v1. ","키를 발급한 지역의 /compatible-mode/v1 기본 URL을 입력하세요. ") :
      provider==="antigravity-api" ? tr("Runs Antigravity Managed Agent (antigravity-preview-09-2026) with your selected Gemini model (e.g. gemini-4-neon, gemini-4-neon:high, gemini-4-argon, gemini-4-carbon). ","선택한 Gemini 모델(gemini-4-neon, gemini-4-neon:high, gemini-4-argon, gemini-4-carbon 등)로 Antigravity Managed Agent를 실행해요. ") :
      provider==="gemini-api" ? tr("Uses Gemini Interactions API (v1). Try gemini-4-neon, gemini-4-neon:high, gemini-4-carbon, gemini-4-argon, gemini-3.8-flash, or gemma-4-31b-it. ","Gemini Interactions API(v1)를 사용해요. gemini-4-neon, gemini-4-neon:high, gemini-4-carbon, gemini-4-argon 등을 입력하세요. ") : "")+
      tr("Studio encrypts this key for your Windows account. It is used for this connection only.","이 연결의 키는 현재 Windows 계정으로 암호화해 저장해요.");
    else keyTip.textContent=provider==="ollama" ? tr("Use the name of an installed Ollama chat model.","이 PC에 설치된 Ollama 채팅 모델 이름을 입력하세요.")
      : provider==="antigravity" ? tr("Uses local Antigravity CLI (`agy`) or falls back to GEMINI_API_KEY Managed Agent. Try gemini-4-neon, gemini-4-neon:high, gemini-4-argon, or gemini-4-carbon.","로컬 Antigravity CLI(`agy`)를 사용하거나 GEMINI_API_KEY로 Antigravity Agent를 호출해요. gemini-4-neon, gemini-4-neon:high 등을 추천해요.")
      : tr("Use a model available to your signed-in CLI account.","이 PC에서 로그인한 계정으로 사용할 수 있는 모델 ID를 입력하세요.");
  }
  let registering=false,registerTab=false,replaceParticipant=null,editingCustomId=null;
  function openEditor(fromTab,name=""){
    registerTab=fromTab;replaceParticipant=null;editingCustomId=null;connection.input.disabled=false;
    editor.reset();error.textContent="";
    if(name){display.input.value=name;modelId.input.value=name;}
    editorLabels();if(!dialog.open)dialog.showModal();display.input.focus();
  }
  window.studioIDE?.makeDialogInteractive(dialog, title);
  addModel.onclick=()=>openEditor(false);
  document.addEventListener("studio-register-tab",e=>openEditor(true,e.detail));
  cancel.onclick=()=>dialog.close();
  function selectConnection(){
    const preset=apiPresets[connection.input.value];
    if(!display.input.value || Object.values(apiPresets).some(([name])=>name===display.input.value))display.input.value=preset?.[0] || "";
    endpoint.input.value=preset?.[1] || "";secret.input.value="";editorLabels();
  }
  connection.input.onchange=selectConnection;
  dialog.addEventListener("close",()=>{secret.input.value="";editingCustomId=null;connection.input.disabled=false;});
  dialog.addEventListener("cancel",e=>{if(registering)e.preventDefault();});
  editor.onsubmit=async e=>{
    e.preventDefault();if(registering)return;
    const root=parent?.root || null;
    const config={name:display.input.value.trim(),provider:connection.input.value,model:modelId.input.value.trim(),base:endpoint.input.value.trim()};
    if(!secret.input.disabled && secret.input.value)config.apiKey=secret.input.value.trim();
    registering=true;fields.disabled=true;cancel.disabled=true;save.disabled=true;error.textContent="";
    try {
      if(editingCustomId){
        const updated=await api.write(api.token,"model/update",{id:editingCustomId,name:config.name,model:config.model,base:config.base,...(config.apiKey?{apiKey:config.apiKey}:{})});
        secret.input.value="";
        (data.customModels ||= {})[updated.id]=updated.name;
        await load(); void refresh();
        dialog.close();
        el("feedback").textContent=tr("Model updated: ","모델을 수정했어요 · ")+updated.name;
        return;
      }
      const added=await api.write(api.token,"model/add",config);
      secret.input.value="";
      (data.customModels ||= {})[added.id]=added.name;
      if(registerTab)data.modelTabs=await api.write(api.token,"model/tab",{ai:added.id,visible:true});
      await load();
      if(replaceParticipant && root && parent?.root===root) {
        const expected=members();
        if(!expected.includes(replaceParticipant))throw Error(tr("Participants changed. Reopen model details.","참여자가 바뀌었어요. 세부 모델을 다시 열어 주세요."));
        const next=[...new Set(expected.map(id=>id===replaceParticipant ? added.id : id))].sort();
        const saved=await api.write(api.token,"message/participants",{root,expected,models:next});
        (data.participants ||= {})[root]=saved;resolveTarget();renderTargets();void refresh();
      } else if(!registerTab && direct && (parent?.root || null)===root && !members().includes(added.id))await toggleMember(added.id);
      dialog.close();
      if(registerTab)document.dispatchEvent(new CustomEvent("studio-tab-registered",{detail:added.id}));
      else addModel.focus({preventScroll:true});
      if(!notice.textContent)el("feedback").textContent=tr("Model added: ","모델을 추가했어요 · ")+added.name;
    } catch(err) {
      const reason=String(err.message || err).replace(/^Error invoking remote method 'studio':\s*(?:Error:\s*)?/,"");
      const local={"This display name already exists.":"이미 사용하는 표시 이름이에요. 다른 이름을 입력하세요.",
        "Enter a display name of 1 to 48 characters.":"표시 이름은 1~48자로 입력하세요.",
        "Enter a model ID without spaces, such as qwen2.5:latest.":"모델 ID에 공백이나 지원하지 않는 문자가 있어요.",
        "Use an HTTPS base URL, or HTTP on localhost, without credentials, query or fragment.":"HTTPS 기본 주소를 입력하세요. 로컬 서버는 HTTP도 사용할 수 있어요. 주소에서 인증 정보와 쿼리를 빼 주세요."};
      error.textContent=korean && Object.hasOwn(local,reason) ? local[reason] : reason;
    } finally {registering=false;fields.disabled=false;cancel.disabled=false;save.disabled=false;}
  };
  editorLabels();
  const fileDialog=node("dialog","model-dialog file-dialog"), fileTitle=node("h2"), findFile=node("input"),
        fileOptions=node("div","file-options"), fileHint=node("p","model-help"), autoFile=btn("qa-button"), cancelFile=btn("qa-button");
  fileTitle.id="file-dialog-title";fileDialog.setAttribute("aria-labelledby",fileTitle.id);
  findFile.type="search";fileHint.setAttribute("role","status");
  fileDialog.append(fileTitle,findFile,autoFile,fileOptions,fileHint,cancelFile);document.body.append(fileDialog);
  let fileList=[];
  function chooseFile(name){
    attached=name;remember();labels();fileDialog.close();body.focus();
  }
  function showFiles(){
    const query=findFile.value.trim().toLocaleLowerCase(), matches=fileList.filter(name=>name.toLocaleLowerCase().includes(query));
    fileOptions.replaceChildren(...matches.slice(0,100).map(name=>{
      const b=btn("variant-option");b.textContent=name;b.onclick=()=>chooseFile(name);return b;
    }));
    fileHint.textContent=matches.length ? (team.mode!=="direct" ? tr("The team receives this file as reference and returns proposals.","팀이 이 파일을 참고해 답변과 제안을 만들어요.") : tr("The selected AI receives the file on send. Review edits in its reply.","보내기를 누르면 선택한 AI가 파일을 읽어요. 답장에서 변경 내용을 확인하고 적용하세요.")) :
      tr("No matching project files.","일치하는 프로젝트 파일이 없어요.");
  }
  attach.onclick=async()=>{
    fileTitle.textContent=tr("Share a project file","프로젝트 파일 연결");
    findFile.placeholder=tr("Search by file or folder name","파일명 또는 폴더명 검색");findFile.setAttribute("aria-label",findFile.placeholder);
    autoFile.textContent=tr("Let the AI find a file","AI가 파일 찾기");cancelFile.textContent=tr("Cancel","취소");
    findFile.value="";fileList=[];fileOptions.replaceChildren();autoFile.disabled=true;
    fileHint.textContent=tr("Loading files…","파일 불러오는 중…");if(!fileDialog.open)fileDialog.showModal();findFile.focus();
    try {
      fileList=await api.read(api.token,"message/files");
      autoFile.disabled=!fileList.length || members().length!==1;
      autoFile.title=tr("One AI chooses a file from the project’s file names.","AI 한 명이 프로젝트 파일명 목록에서 파일 한 개를 선택해요.");showFiles();
    } catch {fileHint.textContent=tr("Could not load the project files.","프로젝트 파일을 불러오지 못했어요.");}
  };
  autoFile.onclick=()=>chooseFile(":auto");findFile.oninput=showFiles;cancelFile.onclick=()=>fileDialog.close();
  detach.onclick=()=>{attached="";skipFolder=mentionsFolder() || linkedFolder();remember();labels();attach.focus();};
  const variantButton=btn("compose-switch"), picker=node("dialog","model-dialog variant-dialog"),
        pickerTitle=node("h2"), pickerForm=node("form"), providers=node("div","variant-providers"),
        pickField=node("fieldset"), prompt=node("legend"), variantSearch=node("input","qa-search"),
        options=node("div","variant-options"),
        manual=node("label"), manualLabel=node("span"), input=node("input"), hint=node("p","model-help"),
        problem=node("p","compose-error"), actions=node("div","model-actions"), cancelPick=btn("qa-button"), apply=node("button","qa-primary");
  variantSearch.type="search"; variantSearch.autocomplete="off";
  pickerTitle.id="variant-title";picker.setAttribute("aria-labelledby",pickerTitle.id);variantButton.setAttribute("aria-haspopup","dialog");
  input.id="variant-id";input.maxLength=160;manual.htmlFor=input.id;manual.append(manualLabel,input);
  providers.setAttribute("role","group");hint.setAttribute("role","status");problem.setAttribute("role","alert");
  apply.id="variant-apply";apply.type="submit";actions.append(cancelPick,apply);
  pickField.append(prompt,variantSearch,options,manual,hint);pickerForm.append(pickerTitle,providers,pickField,problem,actions);picker.append(pickerForm);document.body.append(picker);
  let generation=0, editing="", starting="", editingRoot=null, savingPick=false;
  const apiSetup=btn("qa-button");apiSetup.id="model-api-setup";actions.prepend(apiSetup);
  const builtinApi={"model:qwen":"qwen-api","model:gemini":"gemini-api","model:antigravity":"antigravity-api","model:claude":"claude-api","model:codex":"openai-api","model:deepseek":"deepseek-api"};
  apiSetup.onclick=async()=>{
    const ai=editing;
    try {
      const saved=builtinApi[ai] ? null : await api.read(api.token,"model/connection/"+ai);
      if(editing!==ai || !picker.open)return;
      picker.close();openEditor(!saved && !parent);
      if(!saved && parent)replaceParticipant=ai;
      connection.input.value=saved?.provider || builtinApi[ai];selectConnection();
      if(saved){
        display.input.value=saved.name;modelId.input.value=saved.model;endpoint.input.value=saved.base;
        title.textContent=tr("Update connection key","연결 키 변경");save.textContent=tr("Save key","키 저장");secret.input.focus();
      } else modelId.input.focus();
    } catch {problem.textContent=tr("Could not open API settings.","API 설정을 열지 못했어요.");}
  };
  function indicatePick() {
    const q = variantSearch.value.trim().toLowerCase();
    for(const b of options.children){
      b.setAttribute("aria-pressed",String(b.dataset.value===input.value.trim()));
      b.hidden = Boolean(q) && !(b.textContent + " " + b.dataset.value).toLowerCase().includes(q);
    }
  }
  variantSearch.oninput = indicatePick;
  variantSearch.onkeydown = e => {
    if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      const firstVisible = [...options.children].find(b => !b.hidden);
      if (firstVisible) {
        input.value = firstVisible.dataset.value;
        indicatePick();
        pickerForm.requestSubmit();
      }
    }
  };
  for (const dlg of [dialog, fileDialog, picker]) {
    dlg.addEventListener("click", e => {
      if (e.target === dlg) {
        const r = dlg.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close();
      }
    });
  }
  async function editModel(id) {
    const version=++generation;editing=id;starting=variants()[id] || "";input.value=starting;editingRoot=parent?.root || null;
    variantSearch.value=""; variantSearch.placeholder=tr("Filter models (e.g. neon, argon, carbon, flash, gemma)…","모델 검색 (예: neon, argon, carbon, flash, gemma)…");
    apiSetup.hidden=!builtinApi[id];apiSetup.textContent=tr("Connect with API key","API 키로 연결");
    problem.textContent="";hint.textContent=tr("Loading models…","모델 목록을 불러오는 중…");options.replaceChildren();
    for(const b of providers.children)b.setAttribute("aria-pressed",String(b.dataset.ai===id));
    prompt.textContent=modelName(id);input.placeholder=tr("Default","기본값");
    let result;
    try {result=await api.read(api.token,"model/options/"+id);}
    catch {result={choices:[],unavailable:true};}
    if(version!==generation || !picker.open)return;
    if(Object.hasOwn(apiPresets,result.provider) || result.provider==="compatible"){
      apiSetup.hidden=false;apiSetup.textContent=tr("Change API key","API 키 변경");
    }
    const defaults=result.default || tr("CLI default","CLI 기본값");
    input.placeholder=defaults;
    const choice=(value,text)=>{
      const b=btn("variant-option");b.textContent=text;b.dataset.value=value;
      b.title=value || defaults;
      b.onclick=()=>{input.value=value;indicatePick();};
      b.ondblclick=()=>{input.value=value;indicatePick();pickerForm.requestSubmit();};
      return b;
    };
    options.replaceChildren(choice("",tr("Default · ","기본값 · ")+defaults),...result.choices.map(m=>choice(m,result.labels?.[m] || m)));
    hint.textContent=result.unavailable ? tr("List unavailable. Enter a model ID or use the default.","목록을 불러오지 못했어요. 모델 ID를 직접 입력하거나 기본값을 선택하세요.")
      : tr("Click to select · Double-click to apply immediately.","클릭해 선택 · 더블클릭하면 즉시 적용돼요.");
    indicatePick();
  }
  function openVariantPicker(targetId) {
    const list = members();
    if (!list.length) return;
    const focusId = targetId && list.includes(targetId) ? targetId : list[0];
    pickerTitle.textContent=tr("Model details","세부 모델");providers.setAttribute("aria-label",tr("Participating AI","참여 AI"));
    manualLabel.textContent=tr("Model ID","모델 ID");cancelPick.textContent=tr("Cancel","취소");apply.textContent=tr("Apply to chat","이 대화에 적용");
    providers.replaceChildren(...list.map(id=>{const b=btn("compose-chip");b.textContent=modelName(id);b.dataset.ai=id;b.onclick=()=>void editModel(id);return b;}));
    if(!picker.open)picker.showModal();void editModel(focusId);
  }
  window.studioIDE?.makeDialogInteractive(fileDialog, fileTitle);
  window.studioIDE?.makeDialogInteractive(picker, pickerTitle);
  variantButton.onclick=()=>openVariantPicker();
  input.oninput=indicatePick;cancelPick.onclick=()=>picker.close();
  picker.onclose=()=>{++generation;if(!document.querySelector("dialog[open]"))variantButton.focus({preventScroll:true});};
  picker.oncancel=e=>{if(savingPick)e.preventDefault();};
  pickerForm.onsubmit=async e=>{
    e.preventDefault();if(savingPick)return;
    const value=input.value.trim(), ai=editing, root=editingRoot;
    if(value && !/^[A-Za-z0-9][A-Za-z0-9_./:@+\-]{0,159}$/.test(value)){
      problem.textContent=tr("Enter a valid model ID without spaces.","공백 없이 유효한 모델 ID를 입력하세요.");input.focus();return;
    }
    if(!members().includes(ai) || (parent?.root || null)!==root){
      problem.textContent=tr("Participants changed. Reopen model details.","참여자가 바뀌었어요. 세부 모델을 다시 여세요.");return;
    }
    savingPick=true;pickField.disabled=true;apply.disabled=cancelPick.disabled=true;providers.inert=true;
    try {
      if(root) {
        const saved=await api.write(api.token,"model/select",{root,ai,model:value,expected:starting});
        (data.chatModels ||= {})[root]=saved;void refresh();
      } else {if(value)newVariants[ai]=value;else delete newVariants[ai];}
      remember();renderTargets();picker.close();
    } catch {problem.textContent=tr("Could not save. Reopen model details to check the current selection.","저장하지 못했어요. 세부 모델을 다시 열어 다른 창에서 바뀐 선택을 확인하세요.");void refresh();}
    finally {savingPick=false;pickField.disabled=false;apply.disabled=cancelPick.disabled=false;providers.inert=false;}
  };
  function resolveTarget() {
    if(direct) {
      if (!parent && rows.length) {
        const directIds = new Set(rows.filter(r => r.direct).map(r => r.id));
        const valid = newMembers.filter(id => directIds.has(id));
        if (valid.length) newMembers = valid;
        else if (!userClearedMembers && directIds.size) newMembers = [defaultDirectModel()];
      } else if (!parent && !newMembers.length && !userClearedMembers) {
        newMembers = [defaultDirectModel()];
      }
      dest=rows.find(row=>row.direct && members().includes(row.id)) || null;
      return;
    }
    const id=parent?.to || wanted, task=parent?.task ?? wantedTask;
    dest=rows.find(row=>row.id===id && (row.task ?? null)===(task ?? null)) || null;
    if(dest){family=groupName(dest.agent);direct=Boolean(dest.direct);return;}
    // On a new chat, if a previously remembered session inbox is no longer active, auto-select a direct AI model instead of leaving Send disabled.
    if (!parent && rows.some(r => r.direct) && !userClearedMembers) {
      direct = true;
      if (!newMembers.length) newMembers = [defaultDirectModel()];
      dest = rows.find(row => row.direct && members().includes(row.id)) || null;
    }
  }
  function withProjectModels(directory) {
    const custom=Object.entries(data.customModels || {}).map(([id, name])=>({
      id,agent:name,label:name,direct:true,task:null
    }));
    return directory.filter(row=>!row.id.startsWith("model:custom-")).concat(custom);
  }
  async function load() {
    const n=++loadId;fetching=true;unavailable=false;renderTargets();
    try {
      const result=await api.read(api.token,"message/recipients");
      if(n!==loadId)return;rows=withProjectModels(result);resolveTarget();
    } catch {if(n!==loadId)return;rows=[];dest=null;unavailable=true;}
    finally {if(n===loadId){fetching=false;renderTargets();}}
  }
  function restore(next,readOnly=false) {
    form.hidden=readOnly;readOnlyNote.hidden=!readOnly;
    readOnlyNote.textContent=tr("AI session history · Read only","AI 세션 간에 주고받은 기록 · 읽기 전용");
    parent=next;const saved=drafts[draftKey()];
    const recorded=next && [...thread,...data.messages].filter(m=>m.collaboration && (m.chatRoot || m.id)===next.root).sort((a,b)=>b.id-a.id)[0]?.collaboration;
    team={mode:saved?.team?.mode || recorded?.mode || "direct",lead:saved?.team?.lead || recorded?.lead || ""};
    attached=saved?.attached || "";
    skipFolder=Boolean(saved?.skipFolder);
    body.value=saved?.text || "";autoSize();request=saved?.request || null;search.value="";notice.textContent="";
    wanted=next ? next.to : saved ? saved.to : preferred;wantedTask=next ? next.task : saved ? saved.task : preferredTask;
    direct=next ? Boolean(modelTargets(next.to).length) : (saved?.direct ?? wanted?.startsWith("model:") ?? true);
    family=saved?.family || "";resolveTarget();renderTargets();
  }
  function begin(next,focus=true,readOnly=false) {
    if(busy)return;
    remember();restore(next,readOnly);remember();
    if(focus)body.focus({preventScroll:true});
    void load();
  }
  function place() {
    const container = readerPane;
    if (form.parentElement !== container) container.append(form);
  }
  new MutationObserver(place).observe(document.body,{attributes:true,attributeFilter:["data-pane"]});
  narrow.addEventListener("change",()=>{if(narrow.matches && parent)pane("reader");place();});place();
  newChat.onclick=reset.onclick=()=>{
    userClearedMembers=false;
    if(studioModelTab){newMembers=[studioModelTab];newVariants={};}
    else if(!newMembers.length){newMembers=[defaultDirectModel()];}
    studioNewChat=true;choose(null);pane(narrow.matches ? "reader" : "feed");render();place();begin(null);
  };
  document.addEventListener("studio-model-tab",e=>{
    if(busy)return;
    remember();
    if(!studioModelTab)mainDraft={members:[...newMembers],variants:{...newVariants},parent};
    userClearedMembers=false;
    studioModelTab=e.detail;studioNewChat=true;scope={type:"all"};el("search").value="";
    const next=studioModelTab?null:mainDraft?.parent || null;
    newMembers=studioModelTab?[studioModelTab]:(mainDraft?.members?.length ? mainDraft.members : [defaultDirectModel()]);
    newVariants=studioModelTab?{}:mainDraft?.variants || {};
    choose(next?.id ?? null);pane("feed");render();place();restore(next);
    if(studioModelTab){direct=true;resolveTarget();renderTargets();}
    void load();
  });
  document.addEventListener("studio-open-chat",e=>{
    const destination=context(e.detail);
    place();begin(destination,false,!destination);
  });
  document.addEventListener("studio-scope-change",()=>{if(parent)begin(null,false);});
  async function reveal(id, stillCurrent=()=>true) {
    const result=await api.read(api.token,"thread/"+id);
    const m=result.messages.find(row=>row.id===id);
    if(!m) throw Error("Message unavailable");
    const state=await api.read(api.token,"state");
    if(!stillCurrent())return null;
    for(const s of state.sessions)if((s.key===m.from || s.key===m.to) && !session(s.key))data.sessions.push(s);
    history.set(id,{...m,body:m.body.replace(/\s+/g," ").slice(0,240)});
    studioNewChat=false;scope={type:"all"};el("search").value="";
    if (thread.length && thread[0].id===result.messages[0]?.id) await readThread(selected,false);
    else choose(id);
    render();void refresh();return m;
  }
  function setup() {
    if(storageKey || !data.projectKey)return;
    storageKey="memdex.inline-chat.v1:"+data.projectKey;
    let saved={};
    try {saved=JSON.parse(sessionStorage.getItem(storageKey)) || {};} catch {}
    if (Array.isArray(saved.newMembers)) {
      const valid = saved.newMembers.filter(modelName);
      newMembers = valid.length ? valid : [defaultDirectModel()];
    }
    userClearedMembers = false;
    newVariants=saved.newVariants || {};
    drafts=saved.drafts || {};preferred=saved.preferred || preferred;preferredTask=saved.preferredTask ?? null;
    const latest=context(data.messages[0]);
    const initial=Object.hasOwn(saved,"parent") ? saved.parent : (modelTargets(latest?.to).length ? latest : null);
    studioNewChat=!initial;restore(initial);void load();
    if(parent) {
      if(narrow.matches)pane("reader");
      const opening=parent.id;
      void reveal(opening,()=>parent?.id===opening).catch(()=>{if(parent?.id===opening)begin(null,false);});
    } else {choose(null);reader();}
  }
  // The answer to a pending question becomes the context for the next line in that same chat.
  new MutationObserver(()=>{
    if(!parent || busy)return;
    const reply=thread.findLast(m=>m.id>parent.id && context(m)?.root===parent.root && (direct || m.from===parent.to));
    if(reply){parent=context(reply);remember();}
    controls();
  }).observe(el("reader"),{childList:true});
  document.addEventListener("memdex-state",()=>{
    const signature=JSON.stringify(data.customModels || {});
    const changed=catalogSignature!==signature;
    catalogSignature=signature;
    if(changed)rows=withProjectModels(rows);
    setup();
    if(direct && !changing && (changed || displayedMembers!==JSON.stringify(members()) || shownVariants!==JSON.stringify(selectedVariants()))) {resolveTarget();renderTargets();}
  });setup();
  window.addEventListener("pagehide",remember);
  changeMode.onclick=()=>{
    direct=!direct;chooseDest(null);family="";search.value="";notice.textContent="";
    if(direct)resolveTarget();
    else if(rows.filter(row=>!row.direct).length===1)chooseDest(rows.find(row=>!row.direct));
    remember();renderTargets();
  };
  reload.onclick=load;search.oninput=renderTargets;
  let mentionItems=[], mentionIndex=0, mentionMode="", cachedFiles=null;
  const slashTemplates = () => [
    {id:"/review", label:tr("/review — Review attached file for bugs & edge cases","/review — 첨부 파일 버그·엣지케이스 리뷰"), text:tr("Review this code for correctness, edge cases, and concrete fixes:\n","이 코드의 정확성, 엣지케이스, 구체적 개선점을 리뷰해 주세요:\n")},
    {id:"/fix", label:tr("/fix — Propose a minimal, working fix","/fix — 최소한의 동작하는 수정안 제안"), text:tr("Diagnose the issue and propose a minimal, safe fix:\n","원인을 진단하고 최소한의 안전한 수정안을 제안해 주세요:\n")},
    {id:"/explain", label:tr("/explain — Explain architecture & data flow","/explain — 아키텍처와 데이터 흐름 설명"), text:tr("Explain how this code works, key invariants, and failure modes:\n","이 코드의 동작 방식, 핵심 불변식, 실패 지점을 설명해 주세요:\n")},
    {id:"/test", label:tr("/test — Write focused regression tests","/test — 핵심 회귀 테스트 작성"), text:tr("Design focused unit tests covering the critical paths and edge cases:\n","핵심 경로와 엣지케이스를 검증하는 단위 테스트를 작성해 주세요:\n")},
    {id:"/handoff", label:tr("/handoff — Summarize state for the next agent","/handoff — 다음 에이전트를 위한 인수인계 요약"), text:tr("Summarize what was completed, open risks, and exact next steps for handoff:\n","완료된 내용, 남은 리스크, 다음 단계를 인수인계 형식으로 요약해 주세요:\n")},
  ];
  function closeMention(){mentionBox.hidden=true;mentionItems=[];mentionMode="";mentionIndex=0;}
  function applyMention(item){
    if(mentionMode==="file"){
      const pos=body.selectionStart;
      const before=body.value.slice(0,pos).replace(/(?:^|\s)@[^\s@]*$/,m=>m.startsWith("@")?"":" ");
      body.value=before+body.value.slice(pos);
      attached=item.value;
      closeMention();remember();labels();body.focus();
    } else if(mentionMode==="slash"){
      const cur=body.value;
      body.value=/^\/[a-z]*$/i.test(cur.trim()) ? item.text : item.text + cur;
      closeMention();autoSize();controls();remember();body.focus();
      body.setSelectionRange(body.value.length, body.value.length);
    }
  }
  function drawMention(){
    if(!mentionItems.length){closeMention();return;}
    mentionBox.hidden=false;
    mentionBox.replaceChildren(...mentionItems.map((item,i)=>{
      const b=btn("mention-item");b.setAttribute("role","option");
      b.setAttribute("aria-selected",String(i===mentionIndex));
      b.append(node("span","mention-name",item.label),item.meta?node("small","mention-meta",item.meta):"");
      b.onmousedown=e=>{e.preventDefault();applyMention(item);};
      return b;
    }));
  }
  async function updateMention(){
    const pos=body.selectionStart;
    if(pos!==body.selectionEnd){closeMention();return;}
    const prefix=body.value.slice(0,pos);
    if(direct && /^\/[a-z]*$/i.test(prefix) && pos===body.value.length){
      const q=prefix.toLowerCase();
      mentionMode="slash";
      mentionItems=slashTemplates().filter(t=>t.id.startsWith(q)).map(t=>({label:t.label,text:t.text,meta:"prompt"}));
      mentionIndex=0;drawMention();return;
    }
    const atMatch=direct && members().length && prefix.match(/(?:^|\s)@([^\s@]{0,60})$/);
    if(atMatch){
      const q=atMatch[1].toLowerCase();
      if(!cachedFiles){
        try{cachedFiles=await api.read(api.token,"message/files");}catch{cachedFiles=[];}
      }
      mentionMode="file";
      const hits=cachedFiles.filter(f=>f.toLowerCase().includes(q)).slice(0,10);
      mentionItems=hits.map(f=>({label:f,value:f,meta:tr("attach","첨부")}));
      mentionIndex=0;drawMention();return;
    }
    closeMention();
  }
  function autoSize(){
    body.style.height="auto";
    body.style.height=Math.min(180,Math.max(44,body.scrollHeight))+"px";
  }
  body.oninput=()=>{if(skipFolder && !mentionsFolder() && !linkedFolder())skipFolder=false;autoSize();controls();remember();void updateMention();};
  body.onblur=()=>{setTimeout(closeMention,120);};
  body.oncompositionstart=()=>{composing=true;};body.oncompositionend=()=>{composing=false;};
  body.onkeydown=e=>{
    if(!mentionBox.hidden && mentionItems.length){
      if(e.key==="ArrowDown"){e.preventDefault();mentionIndex=(mentionIndex+1)%mentionItems.length;drawMention();return;}
      if(e.key==="ArrowUp"){e.preventDefault();mentionIndex=(mentionIndex-1+mentionItems.length)%mentionItems.length;drawMention();return;}
      if(e.key==="Escape"){e.preventDefault();closeMention();return;}
      if((e.key==="Enter" || e.key==="Tab") && !e.shiftKey && !e.isComposing && !composing){
        e.preventDefault();applyMention(mentionItems[mentionIndex]);return;
      }
    }
    if(e.key!=="Enter" || e.shiftKey || e.altKey || e.isComposing || composing || e.keyCode===229)return;
    e.preventDefault();
    if(!e.repeat && !send.disabled)form.requestSubmit();
  };
  body.oncontextmenu = e => {
    e.preventDefault();
    const sel = body.value.slice(body.selectionStart, body.selectionEnd);
    window.studioIDE?.openContextMenu(e.clientX, e.clientY, [
      { label: tr("Cut", "잘라내기"), disabled: !sel || body.readOnly, run: () => { window.studioIDE?.copy(sel); body.setRangeText("", body.selectionStart, body.selectionEnd, "end"); body.dispatchEvent(new Event("input")); body.focus(); } },
      { label: tr("Copy", "복사"), disabled: !sel, run: () => window.studioIDE?.copy(sel) },
      { label: tr("Paste", "붙여넣기"), disabled: body.readOnly, run: async () => { try { const txt = await navigator.clipboard.readText(); if (txt) { body.setRangeText(txt, body.selectionStart, body.selectionEnd, "end"); body.dispatchEvent(new Event("input")); body.focus(); } } catch {} } },
      { label: tr("Select all", "전체 선택"), disabled: !body.value, run: () => { body.focus(); body.select(); } },
      { type: "sep" },
      direct ? { label: tr("Attach project file…", "프로젝트 파일 첨부…"), hint: "@", disabled: attach.disabled, run: () => attach.click() } : null,
      { label: tr("Browse Skills Registry…", "스킬 레지스트리 열기…"), hint: "Ctrl+Shift+S", run: () => document.dispatchEvent(new Event("studio-open-skills")) },
      { label: tr("Insert /review template", "/review 템플릿 삽입"), run: () => { body.value = slashTemplates()[0].text + body.value; autoSize(); controls(); remember(); body.focus(); } },
      { label: tr("Insert /fix template", "/fix 템플릿 삽입"), run: () => { body.value = slashTemplates()[1].text + body.value; autoSize(); controls(); remember(); body.focus(); } },
      { type: "sep" },
      { label: tr("Clear draft", "작성 내용 지우기"), danger: true, disabled: !body.value, run: () => { body.value = ""; autoSize(); controls(); remember(); body.focus(); } },
    ]);
  };
  function ensureDirectModel() {
    if (!direct) { direct = true; resolveTarget(); renderTargets(); }
    if (!members().length) {
      const fallback = rows.find(r => r.direct && r.id === "model:antigravity")?.id
        || rows.find(r => r.direct)?.id || "model:antigravity";
      if (!parent) { newMembers = [fallback]; resolveTarget(); remember(); renderTargets(); }
    }
  }
  document.addEventListener("studio-cmd-new-chat",()=>{
    if(!newChat.disabled){newChat.click();body.focus();}
  });
  document.addEventListener("studio-cmd-model-details",()=>{
    ensureDirectModel();
    if(members().length)openVariantPicker();
  });
  document.addEventListener("studio-cmd-edit-ai",async e=>{const id=e.detail;if(!id)return;if(!members().includes(id))await toggleMember(id);openVariantPicker(id);});
  document.addEventListener("studio-cmd-api-ai",e=>{if(e.detail)void openApiFor(e.detail);});
  document.addEventListener("studio-cmd-edit-custom",e=>{if(e.detail)void openCustomEditor(e.detail);});
  document.addEventListener("studio-cmd-remove-custom",e=>{if(e.detail)void deleteCustomModel(e.detail);});
  document.addEventListener("studio-cmd-add-model",()=>{
    ensureDirectModel();
    if(!addModel.hidden)addModel.click();
  });
  document.addEventListener("studio-cmd-attach-file",()=>{
    ensureDirectModel();
    if(!attach.hidden && !attach.disabled)attach.click();
  });
  document.addEventListener("studio-cmd-slash-menu",()=>{
    ensureDirectModel();
    body.focus();
    mentionMode="slash";
    mentionItems=slashTemplates().map(t=>({label:t.label,text:t.text,meta:"prompt"}));
    mentionIndex=0;
    drawMention();
  });
  document.addEventListener("studio-cmd-quote",e=>{
    const raw = String(e.detail || "").trim();
    if(!raw)return;
    const quoted = raw.split(/\r?\n/).slice(0, 6).map(l=>"> "+l).join("\n")+"\n\n";
    body.value = quoted + body.value; autoSize(); controls(); remember(); body.focus();
  });
  document.addEventListener("studio-cmd-insert-text",e=>{
    const raw = String(e.detail || "");
    if(!raw)return;
    body.value = raw + body.value; autoSize(); controls(); remember(); body.focus();
  });
  document.addEventListener("studio-starter-prompt",async e=>{
    const d = e.detail || {};
    ensureDirectModel();
    if(d.mode && window.studioCollaboration.labels[d.mode]){
      team={mode:d.mode,lead:members()[0] || ""};attached="";
      if(d.mode!=="direct" && members().length<2){aiFolded=false;syncFold();}
    }
    if (d.models && Array.isArray(d.models)) {
      if (!parent) { newMembers = [...new Set(d.models)].sort(); resolveTarget(); remember(); renderTargets(); }
      else await setMembers(d.models);
    }
    if (d.file === ":auto") {
      if (!cachedFiles) { try { cachedFiles = await api.read(api.token, "message/files"); } catch { cachedFiles = []; } }
      const fitsAuto = members().length === 1 && cachedFiles.length > 0;
      attached = fitsAuto ? ":auto" : "";
      if (!fitsAuto) {
        window.studioIDE?.toast(tr("Prompt ready · Select 1 AI for auto file pick, or use @ to attach a file.", "프롬프트 입력됨 · AI 1명 선택 시 자동 파일 찾기가 동작하며, @로 직접 파일을 지정할 수도 있어요."));
      }
    } else if (d.file) {
      attached = d.file;
    }
    if (d.text) {
      body.value = d.text; autoSize(); controls(); remember(); labels(); body.focus();
      body.setSelectionRange(body.value.length, body.value.length);
    }
  });
  form.onsubmit=async e=>{
    e.preventDefault();
    if(form.hidden || send.disabled || composing)return;
    const owner=draftKey(),address=dest;
    const payload={to:address.id,task:address.task,reply:parent?.id || null,text:body.value.trim()};
    if(direct){payload.models=[...members()].sort();payload.variants=selectedVariants();payload.collaboration={...team};}
    if(direct && (team.mode==="direct"?sharedFile():attached))payload.file=team.mode==="direct"?sharedFile():attached;
    const signature=JSON.stringify(payload);
    if(request?.signature!==signature)request={signature,key:crypto.randomUUID()};
    busy=true;notice.textContent="";remember();controls();
    let receipt;
    try {
      receipt=await api.write(api.token,"message",{...payload,key:request.key});
    } catch(err) {
      const reason=String(err.message || "").replace(/^Error invoking remote method 'studio':\s*(?:Error:\s*)?/,"");
      notice.textContent=tr("Could not send. ","전송하지 못했어요. ")+(reason.includes("Recipient changed") ? tr("Refresh recipients and choose again.","받는 AI를 새로고침하고 다시 선택하세요.") : reason);
      busy=false;renderTargets();return;
    }
    delete drafts[owner];body.value="";attached="";skipFolder=false;request=null;preferred=address.id;preferredTask=address.task ?? null;
    aiFolded=true;syncFold();
    if(!parent && direct)(data.chatModels ||= {})[receipt.id]=payload.variants;
    parent={id:receipt.id,root:parent?.root || receipt.id,to:payload.models?.length>1 ? "models:"+payload.models.map(id=>id.slice(6)).join("+") : address.id,task:address.task};
    remember();renderTargets();
    try {
      const sent=await reveal(receipt.id);
      scrollToLatest();
      parent=context(sent) || parent;
      const reply=thread.findLast(m=>m.reply===sent.id && (payload.models?.includes(m.from) || m.from===address.id));
      if(reply)parent=context(reply) || parent;
      el("feedback").textContent=tr("Message sent.","메시지를 보냈어요.");
    } catch {el("feedback").textContent=tr("Sent #","#")+receipt.id+tr(". Reopen the chat to view it."," 전송 완료. 대화를 다시 열면 볼 수 있어요.");}
    finally {busy=false;remember();renderTargets();body.focus({preventScroll:true});}
  };
  el("language").addEventListener("click",()=>{editorLabels();renderTargets();});
  renderTargets();
})();
