"use strict";

(() => {
  const api = window.memdexStudio;
  const msg = (en, ko) => korean ? ko : en;
  const sources = {memdex:"Memdex", all:"IDE", codex:"Codex", claude:"Claude", antigravity:"Antigravity", gemini:"Gemini IDE"};
  const workspace = el("message-workspace");
  const bar = node("nav","chat-sources");
  workspace.before(bar);
  const buttons = {};
  const modelBar = node("div","model-tab-strip"), manage = node("button","manage-tabs");
  const live = !new URL(location.href).searchParams.has("history");
  for (const [key,name] of Object.entries(sources)) {
    const button = node("button","",name); button.type = "button"; button.dataset.source = key;
    button.onclick = () => {chosen = true; selectSource(key);};
    bar.append(button); buttons[key] = button;
  }
  manage.type="button"; manage.setAttribute("aria-haspopup","dialog");bar.append(modelBar,manage);
  manage.hidden=!live;
  const panel=node("dialog","model-dialog tab-manager"), panelTitle=node("h2"), close=node("button","qa-button");
  const query=node("input","qa-search"), registered=node("div","tab-options");
  const registeredTitle=node("h3"), manual=node("button","qa-button");
  const tabStatus=node("p","model-help"), panelHeading=node("div","tab-heading");
  panelTitle.id="model-tabs-title";panel.setAttribute("aria-labelledby",panelTitle.id);
  close.type=manual.type="button";query.type="search";tabStatus.setAttribute("role","status");
  panelHeading.append(panelTitle,close);panel.append(panelHeading,query,registeredTitle,registered);
  const catalogSpecs = [
    {endpoint:"model/antigravity", provider:"antigravity", name:"Antigravity (Gemini)"},
    {endpoint:"model/gemini-catalog", provider:"gemini", prefix:"gemini-api/", name:"Gemini Models (API)"},
    {endpoint:"model/gemini", provider:"gemini", name:"Gemini CLI"},
    {endpoint:"model/qwen-code", provider:"qwen-code", name:"Qwen Code"},
  ];
  const catalogs = catalogSpecs.map(spec=>{
    const title=node("h3"), list=node("div","tab-options"), notice=node("p","model-help");notice.setAttribute("role","status");
    panel.append(title,list,notice);
    return {...spec,title,list,notice,models:{},state:""};
  });
  panel.append(tabStatus,manual);
  document.body.append(panel);
  window.studioIDE?.makeDialogInteractive(panel, panelHeading);
  let updating=false, catalogVersion=0;
  const modelTitle=id=>["model:codex","model:claude"].includes(id) ? modelName(id)+" AI" : modelName(id);
  function updateTabs() {
    const ids=data.modelTabs || [], focused=document.activeElement;
    for(const b of [...modelBar.children]) if(!ids.includes(b.dataset.source)) b.remove();
    for(const id of ids) {
      let b=[...modelBar.children].find(item=>item.dataset.source===id);
      if(!b){
        b=node("button");b.type="button";b.dataset.source=id;
        b.onclick=()=>{chosen=true;selectSource(id);};
        b.oncontextmenu=e=>{
          e.preventDefault();
          const isCustom=id.startsWith("model:custom-");
          const items=[
            {label:msg("Open tab","탭 열기"), run:()=>{chosen=true;selectSource(id);}},
            live ? {label:msg("Model details…","세부 모델 설정…"), run:()=>document.dispatchEvent(new CustomEvent("studio-cmd-edit-ai",{detail:id}))} : null,
            live ? {label:isCustom ? msg("Edit custom model…","커스텀 모델 편집…") : msg("Connect with API key…","API 키로 연결…"),
              run:()=>document.dispatchEvent(new CustomEvent(isCustom ? "studio-cmd-edit-custom" : "studio-cmd-api-ai",{detail:id}))} : null,
            {type:"sep"},
            live ? {label:msg("Hide tab","탭 숨기기"), run:()=>void changeTab(id,false)} : null,
            {label:msg("Copy model ID","모델 ID 복사"), hint:id, run:()=>window.studioIDE?.copy(id)},
          ];
          if(live && isCustom) items.push({type:"sep"},{label:msg("Delete custom model","커스텀 모델 삭제"), danger:true, run:()=>document.dispatchEvent(new CustomEvent("studio-cmd-remove-custom",{detail:id}))});
          window.studioIDE?.openContextMenu(e.clientX, e.clientY, items);
        };
        modelBar.append(b);
      }
      b.textContent=modelTitle(id);b.setAttribute("aria-pressed",String(source===id));
    }
    if(focused?.dataset.source && !focused.isConnected) (live?manage:buttons.memdex).focus();
  }
  function renderManager() {
    if(!panel.open)return;
    const term=query.value.trim().toLowerCase(), pinned=data.modelTabs || [];
    const matches=(...values)=>values.join(" ").toLowerCase().includes(term);
    close.disabled=manual.disabled=updating;
    function option(label,detail,fn) {
      const b=node("button","tab-option");b.type="button";b.disabled=updating;
      b.append(node("span","",label),node("small","",detail));b.onclick=fn;return b;
    }
    const entries=Object.keys({...directModels,...data.customModels}).filter(id=>matches(modelTitle(id)));
    registered.replaceChildren(...entries.map(id=>{
      const active=pinned.includes(id);
      const b=option(modelTitle(id),active?msg("Hide tab","탭 숨기기"):msg("Add tab","탭 추가"),()=>changeTab(id,!active));
      b.setAttribute("aria-pressed",String(active));return b;
    }));
    let any=entries.length>0;
    for(const catalog of catalogs){
      const models=Object.entries(catalog.models).filter(([id,name])=>matches(id,name,catalog.name));
      catalog.list.replaceChildren(...models.map(([model,label])=>{
        const name=catalog.provider==="gemini" && model==="auto" ? "Gemini Auto" :
          catalog.provider==="antigravity" ? label+" · AGY" : label;
        const modelVal=(catalog.prefix || "")+model;
        return option(name,model,()=>changeTab(null,true,{name,model:modelVal,provider:catalog.provider}));
      }));
      catalog.title.textContent=catalog.name;
      catalog.title.hidden=!models.length && catalog.state==="ready" && !!term;
      catalog.notice.textContent=catalog.state==="loading"?msg("Loading models…","모델을 불러오는 중…"):
        catalog.state==="failed"?msg("Check CLI installation and sign-in.","CLI 설치와 로그인 상태를 확인하세요."):
        !Object.keys(catalog.models).length?msg("No models listed by CLI.","CLI가 제공한 모델이 없어요."):"";
      any ||= !!models.length;
    }
    registeredTitle.hidden=!entries.length;
    tabStatus.textContent=!any && catalogs.every(c=>c.state==="ready") ? msg("No matching models.","일치하는 모델이 없어요."):"";
  }
  async function changeTab(id,visible,config) {
    if(updating)return;
    updating=true;renderManager();
    try {
      if(config){const added=await api.write(api.token,"model/add",config);id=added.id;(data.customModels ||= {})[id]=added.name;}
      data.modelTabs=await api.write(api.token,"model/tab",{ai:id,visible});
      updateTabs();panel.close();chosen=true;
      if(visible || source===id)selectSource(visible?id:"memdex");
      (visible?[...modelBar.children].find(b=>b.dataset.source===id):manage)?.focus();
    }catch(err){
      tabStatus.textContent=String(err.message || err).replace(/^Error invoking remote method 'studio':\s*(?:Error:\s*)?/,"");
    }finally{updating=false;panel.querySelectorAll("button").forEach(b=>b.disabled=false);}
  }
  manage.onclick=async()=>{
    if(!data.projectKey)return;
    query.value="";for(const c of catalogs){c.models={};c.state="loading";}
    if(!panel.open)panel.showModal();renderManager();query.focus();
    const version=++catalogVersion;
    await Promise.all(catalogs.map(async c=>{
      try{const models=await api.read(api.token,c.endpoint);if(version!==catalogVersion)return;c.models=models;c.state="ready";}
      catch{if(version!==catalogVersion)return;c.state="failed";}
      if(!updating)renderManager();
    }));
  };
  close.onclick=()=>panel.close();panel.oncancel=e=>{if(updating)e.preventDefault();};
  query.oninput=renderManager;
  manual.onclick=()=>{
    const name=query.value.trim();panel.close();
    document.dispatchEvent(new CustomEvent("studio-register-tab",{detail:name}));
  };

  const library = node("section","chat-library");
  const sidebar = node("section","chat-index"), detail = node("section","chat-detail");
  const heading = node("h2"), search = node("input","qa-search"), list = node("div","chat-list scroll");
  const refresh = node("button","qa-button"), top = node("header","chat-index-head");
  const sourceFilter = node("select", "qa-search");
  for (const key of Object.keys(sources).filter(k=>k!=="memdex")) {
    const option=node("option","",sources[key]); option.value=key; sourceFilter.append(option);
  }
  sourceFilter.onchange=()=>{chosen=true;selectSource(sourceFilter.value);};
  const sourceHelp=node("p","chat-info");
  search.type = "search"; refresh.type = "button"; refresh.onclick = () => loadList(true);
  top.append(heading,refresh); sidebar.append(top,sourceHelp,sourceFilter,search,list);
  const back = node("button","qa-button chat-back"), title = node("h2","chat-title");
  back.type = "button"; title.tabIndex = -1;
  const detailHead = node("header","chat-detail-head"), transcript = node("div","chat-transcript scroll");
  const turns = node("div"), info = node("p","chat-info"), more = node("button","qa-button chat-more");
  info.setAttribute("role","status"); more.type = "button";
  detailHead.append(back,title); transcript.append(turns,info,more); detail.append(detailHead,transcript);
  library.append(sidebar,detail); workspace.append(library); library.hidden = true;

  let source = "memdex", chosen = false, groups = {}, records = [], selectedChat = null;
  let listVersion = 0, version = 0, loading = false, next = null, status = "", skipped = 0;
  let listState = "idle", listError = "", readError = "", loaded = false;
  let firstProject = !new URL(location.href).searchParams.has("pane");
  el("view-qa").addEventListener("click",() => {firstProject = false;});
  const mobile = matchMedia("(max-width:790px)");
  const displayName = row => row.title || sources[row.source]+" · "+row.id.split(":")[1].slice(0,8);
  const matchesSource = row => source==="all" || row.source===source;
  const historyKey = () => "memdex.studio.history."+(data.projectKey || groups.key || "");
  function labels() {
    el("view-messages").textContent = msg("Conversations","대화");
    el("qa-conversations").textContent = msg("Project conversations","프로젝트 대화 보기");
    bar.setAttribute("aria-label",msg("Conversation source","대화 출처"));
    manage.textContent=msg("+ Add tab","+ 탭 추가");manage.disabled=!data.projectKey;
    panelTitle.textContent=msg("Project chat tabs","프로젝트 대화 탭");close.textContent=msg("Close","닫기");
    query.placeholder=msg("Search by name or model ID","이름 또는 모델 ID 검색");query.setAttribute("aria-label",query.placeholder);
    registeredTitle.textContent=msg("Project models","프로젝트 모델");
    manual.textContent=msg("Register another model…","다른 모델 직접 등록…");
    for (const [key,button] of Object.entries(buttons)) {
      const count = key === "memdex" ? groups.messages : key === "all" ? records.length || undefined : groups[key];
      const text = (key==="memdex" ? msg("AI conversations","AI 대화") : key==="all" ? msg("IDE history","IDE 기록") : sources[key])+(count == null ? "" : " · "+count);
      if (button.textContent !== text) button.textContent = text;
      button.hidden = key!=="memdex" && key!=="all";
      button.setAttribute("aria-pressed",String(source===key || key==="all" && !source.startsWith("model:") && source!=="memdex"));
    }
    heading.textContent = msg("Project IDE history","프로젝트 IDE 기록");
    sourceHelp.textContent=msg("Read-only local conversations. Save summaries in Project memory to reuse them.","이 프로젝트의 로컬 대화 · 읽기 전용. 프로젝트 기억에서 요약을 수집해 다른 AI와 공유하세요.");
    sourceFilter.setAttribute("aria-label",msg("Filter by IDE","IDE별 필터"));
    sourceFilter.options[0].textContent=msg("All IDEs","모든 IDE");
    sourceFilter.value=source;
    refresh.textContent = msg("Refresh","새로고침");
    search.placeholder = msg("Search chat titles","채팅 제목 검색"); search.setAttribute("aria-label",search.placeholder);
    back.textContent = msg("Chat list","채팅 목록");
    more.textContent = readError ? msg("Try again","다시 읽기") : msg("Read more","다음 내용 읽기");
    library.setAttribute("aria-label",heading.textContent);
    sidebar.setAttribute("aria-label",msg("Chat list","채팅 목록")); detail.setAttribute("aria-label",msg("Conversation","대화 본문"));
  }
  function renderList() {
    if (source === "memdex") return;
    const query = search.value.trim().toLocaleLowerCase();
    const rows = records.filter(r => matchesSource(r) && (displayName(r)+" "+sources[r.source]).toLocaleLowerCase().includes(query));
    const focus = document.activeElement?.dataset.chat;
    const items = rows.map(row => {
      const b = node("button","chat-row"); b.type = "button"; b.dataset.chat = row.id;
      b.setAttribute("aria-current",String(selectedChat?.id === row.id));
      b.append(node("span","chat-name",displayName(row)),node("time","chat-date",sources[row.source]+" · "+date(row.seen,true)));
      b.onclick = () => openChat(row,true);
      return b;
    });
    let empty;
    if (listState === "loading") empty = t("loading");
    else if (listState === "error") empty = listError;
    else empty = query ? msg("No matching titles.","일치하는 채팅 제목이 없어요.") :
      msg("No local "+sources[source]+" chats for this project.","이 프로젝트에 저장된 "+sources[source]+" 채팅이 없어요.");
    list.replaceChildren(...(items.length ? items : [node("p","chat-info",empty)]));
    if (focus) list.querySelector('[data-chat="'+CSS.escape(focus)+'"]')?.focus({preventScroll:true});
  }
  function renderStatus() {
    more.hidden = !selectedChat || (next === null && !readError);
    more.disabled = loading;
    let note = "";
    if (readError) note = readError;
    else if (loading) note = t("loading");
    else if (status==="empty") note = msg("No user or assistant text in this chat.","이 채팅에 표시할 사용자·어시스턴트 텍스트가 없어요.");
    else if (status==="continue") note = msg("More records are available.","뒤에 이어지는 기록이 있어요.");
    if (skipped) note += " "+msg("Large records skipped: ","크기가 큰 기록을 건너뜀 · ")+skipped;
    info.textContent = note.trim(); info.hidden = !info.textContent;
    more.textContent = readError ? msg("Try again","다시 읽기") : msg("Read more","다음 내용 읽기");
    title.textContent = selectedChat ? displayName(selectedChat) : msg("Select a chat","채팅을 선택하세요");
  }
  function renderTurn(turn) {
    const article = node("article","chat-turn"), header = node("header");
    article.dataset.role = turn.role;
    const who = node("strong","",turn.role === "user" ? msg("You","사용자") : sources[selectedChat?.source] || "AI");
    const when = new Date(turn.time);
    header.append(who);
    if (turn.time && Number.isFinite(when.valueOf())) header.append(node("time","chat-date",date(when.valueOf()/1000,true)));
    article.append(header,node("p","chat-body",turn.text));
    return article;
  }
  async function readPage() {
    if (!selectedChat || loading) return;
    const ticket = version, chat = selectedChat;
    loading = true; readError = ""; renderStatus();
    try {
      // Pages with only tool records need no extra click before the first visible turn.
      for (let pages=0; pages<5; pages++) {
        const page = await api.read(api.token,"ide/chat/"+chat.id+"/"+(next || 0));
        if (ticket !== version) return;
        turns.append(...page.messages.map(renderTurn));
        skipped += page.skipped; next = page.next;
        if (page.messages.length || next === null) break;
      }
      status = next !== null ? "continue" : turns.childElementCount ? "" : "empty";
    } catch {
      if (ticket === version) readError = msg("Could not read this chat. Refresh the list if it moved.",
                                             "채팅을 읽지 못했어요. 파일이 이동했다면 목록을 새로고침하세요.");
    } finally {
      if (ticket === version) {loading = false; renderStatus();}
    }
  }
  function clearChat() {
    version++; selectedChat = null; next = null; loading = false; skipped = 0; status = ""; readError = "";
    turns.replaceChildren(); renderStatus(); library.classList.remove("reading");
  }
  function openChat(row, focus=false) {
    try { localStorage.setItem(historyKey()+".chat",row.id); } catch {}
    clearChat(); selectedChat = row; renderList(); renderStatus();
    library.classList.add("reading"); transcript.scrollTop = 0;
    if (focus) title.focus({preventScroll:true});
    void readPage();
  }
  async function loadList(force=false) {
    const ticket = ++listVersion;
    listState = "loading"; refresh.disabled = true; renderList();
    try {
      const data = await api.read(api.token,force ? "ide/refresh" : "ide/chats");
      if (ticket !== listVersion) return;
      records = data; loaded = true; listState = "ready";
      groups = {...groups,codex:data.filter(r=>r.source==="codex").length,claude:data.filter(r=>r.source==="claude").length,
                antigravity:data.filter(r=>r.source==="antigravity").length,gemini:data.filter(r=>r.source==="gemini").length};
      labels();
      const selected = records.find(r=>r.id===selectedChat?.id);
      if (selected && force) openChat(selected);
      else if (!selected) {
        clearChat();
        let saved; try { saved=localStorage.getItem(historyKey()+".chat"); } catch {}
        const first=records.find(r=>matchesSource(r) && r.id===saved) || records.find(matchesSource);
        if (first && !mobile.matches && !search.value) openChat(first);
      }
      renderList();
      if (force) document.dispatchEvent(new Event("studio-chat-refresh"));
    } catch {
      if (ticket !== listVersion) return;
      loaded = false; listState = "error";
      listError = msg("Could not load chats. Try Refresh.","채팅 목록을 읽지 못했어요. 새로고침으로 다시 시도하세요.");
      renderList();
    } finally {if (ticket === listVersion) refresh.disabled = false;}
  }
  function selectSource(key) {
    if(document.querySelector("#compose-body")?.readOnly)return;
    const previous=source;
    if(previous===key && key.startsWith("model:"))return;
    source = key; listVersion++; refresh.disabled = false;
    const ide=key==="all" || key==="codex" || key==="claude" || key==="antigravity" || key==="gemini";
    try { localStorage.setItem(historyKey()+".source",key); } catch {}
    document.body.classList.toggle("studio-ide",ide);
    library.hidden = !ide; search.value = "";
    clearChat(); labels();updateTabs();
    if(key.startsWith("model:") || previous.startsWith("model:")){
      const ai=key.startsWith("model:")?key:"";
      if(live)document.dispatchEvent(new CustomEvent("studio-model-tab",{detail:ai}));
      else {studioModelTab=ai;studioNewChat=false;scope={type:"all"};choose(null);pane("feed");render();}
    }
    if (ide) {
      renderList(); void loadList();
    }
  }
  document.addEventListener("memdex-state",()=>{
    if(source.startsWith("model:") && !data.modelTabs?.includes(source))selectSource("memdex");
    updateTabs();labels();if(!updating)renderManager();
  });
  document.addEventListener("studio-tab-registered",e=>{chosen=true;selectSource(e.detail);});
  document.addEventListener("studio-open-tab-manager",()=>{if(!manage.hidden && !manage.disabled)manage.click();});
  document.addEventListener("studio-switch-source",e=>{
    if(!e.detail)return;
    if(el("qa-workspace") && !el("qa-workspace").hidden)el("view-messages")?.click();
    chosen=true;selectSource(e.detail);
  });
  document.addEventListener("studio-open-local-chat",async e=>{
    if(!e.detail)return;
    el("view-messages").click();chosen=true;selectSource("all");
    await loadList();
    const row=records.find(r=>r.id===e.detail);
    if(row)openChat(row,true);
    else window.studioIDE?.toast(msg("Source transcript is no longer available.","원본 대화가 현재 로컬 기록에 없어요."));
  });
  search.oninput = renderList; more.onclick = readPage;
  back.onclick = () => {library.classList.remove("reading"); (list.querySelector('[aria-current="true"]') || search).focus();};
  document.addEventListener("studio-catalog",event => {
    groups = event.detail;
    if (firstProject && groups.key) {
      firstProject = false;
      if (!groups.tasks && (groups.messages || groups.codex || groups.claude)) el("view-messages").click();
    }
    if (!chosen && groups.key && !el("message-workspace").hidden) defaultSource();
    labels();
  });
  function defaultSource() {
    const liveProject = !new URL(location.href).searchParams.has("history");
    let saved; try { saved=localStorage.getItem(historyKey()+".source"); } catch {}
    const best = saved && (sources[saved] || data.modelTabs?.includes(saved)) ? saved :
      liveProject || groups.messages || !(groups.codex || groups.claude) ? "memdex" : "all";
    if (source !== best) selectSource(best);
  }
  el("view-messages").addEventListener("click",() => {
    if (!chosen) defaultSource();
    if (!library.hidden && !loaded && listState!=="loading") void loadList();
  });
  el("qa-conversations").addEventListener("click",() => {if (!library.hidden) search.focus();});
  el("language").addEventListener("click",() => {
    labels(); renderList(); renderStatus();
    for (const elem of turns.querySelectorAll('[data-role="user"] strong')) elem.textContent = msg("You","사용자");
  });
  document.addEventListener("keydown",e => {
    if (!library.hidden && !panel.open && !workspace.hidden && (e.key==="/" || e.code==="Slash") && !e.isComposing &&
        !document.querySelector("dialog[open]") &&
        !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest("input,textarea,[contenteditable=true],.xterm")) {
      e.preventDefault(); e.stopPropagation(); library.classList.remove("reading"); search.focus();
    }
  },true);
  labels(); updateTabs(); renderStatus();
})();
