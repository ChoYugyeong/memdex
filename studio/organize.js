"use strict";
(() => {
  const api=window.memdexStudio,tr=(en,ko)=>korean?ko:en;
  const trigger=node("button","qa-button organize-trigger");trigger.type="button";
  trigger.setAttribute("aria-haspopup","dialog");trigger.setAttribute("aria-controls","project-organize");
  document.querySelector(".drawer-footer").prepend(trigger);
  const dialog=node("dialog","organize-dialog"),title=node("h2"),head=node("header","organize-head"),close=node("button","qa-button");
  dialog.id="project-organize";title.id="organize-title";dialog.setAttribute("aria-labelledby",title.id);
  close.type="button";close.onclick=()=>dialog.close();head.append(title,close);
  const intro=node("p","organize-intro"),bar=node("div","organize-actions"),scan=node("button","qa-primary");
  scan.type="button";scan.id="organize-scan";
  const status=node("p","organize-status");status.setAttribute("role","status");status.setAttribute("aria-live","polite");
  bar.append(scan,status);
  const aiSettings=node("details","organize-ai"),aiSummary=node("summary"),aiBar=node("div","organize-actions");
  const modelLabel=node("label"),modelText=node("span"),model=node("select"),ask=node("button","qa-button"),aiStatus=node("p","organize-help");
  model.id="organize-model";modelLabel.htmlFor=model.id;modelLabel.append(modelText,model);ask.type="button";
  aiStatus.setAttribute("role","status");aiBar.append(modelLabel,ask);aiSettings.append(aiSummary,aiBar,aiStatus);
  const tabs=node("nav","organize-tabs"),catalog=node("button"),memory=node("button"),all=node("button");
  for(const b of [all,catalog,memory])b.type="button";
  tabs.append(all,catalog,memory);
  const error=node("p","organize-error");error.setAttribute("role","alert");
  const list=node("div","organize-list"),foot=node("footer","organize-actions organize-footer"),apply=node("button","qa-primary"),undo=node("button","qa-button"),selection=node("span","organize-help");
  apply.type=undo.type="button";apply.id="organize-apply";undo.id="organize-undo";foot.append(selection,apply,undo);
  const body=node("div","organize-body");body.append(head,intro,bar,aiSettings,tabs,error,list);
  dialog.append(body,foot);document.body.append(dialog);
  let dataState=null,busy=false,scope="all",chosen=new Set(),poll,version=0,renderKey="",modelError="",returnFocus;
  const catalogKinds=new Set(["group","archive"]);
  const isReady=()=>dataState?.plan?.state==="ready" && !dataState.plan.expired;
  function labels(){
    trigger.textContent=tr("Organize projects…","프로젝트 정리…");trigger.disabled=!data.projectKey;
    title.textContent=tr("Organize projects","프로젝트 정리");close.textContent=tr("Close","닫기");
    intro.textContent=tr("Review project groups, inactive projects, duplicate memory and unfinished work. Select what to apply; each batch can be undone. Source files and conversations stay in place.","프로젝트 묶음·비활성 항목·중복 기억·미완료 작업을 함께 점검해요. 선택한 후보만 적용하고, 적용 기록은 되돌릴 수 있어요. 원본 파일과 대화는 그대로 유지됩니다.");
    scan.textContent=busy?tr("Working…","처리 중…"):tr("Find candidates","정리 후보 찾기");
    aiSummary.textContent=tr("Optional · local AI advice","선택 사항 · 로컬 AI 도움");
    modelText.textContent=tr("Ollama model","Ollama 모델");ask.textContent=["interrupted","failed"].includes(dataState?.plan?.ai_state)?tr("Retry AI advice","AI 설명 다시 시도"):tr("Explain priorities","우선순위·이유 제안");
    all.textContent=tr("All","전체");catalog.textContent=tr("Project list","프로젝트 목록");memory.textContent=tr("Memory & work","기억·작업·대화");
    for(const [button,id] of [[all,"all"],[catalog,"catalog"],[memory,"memory"]])button.setAttribute("aria-pressed",String(scope===id));
    const running=dataState?.plan?.ai_state==="running";
    scan.disabled=busy || running;ask.disabled=busy || running || !isReady() || !dataState?.plan?.items.length || !model.value || dataState.plan.ai_state==="completed";
    model.disabled=busy || running;
    apply.disabled=busy || !isReady() || !chosen.size;
    apply.textContent=tr("Apply selected","선택 항목 적용")+(chosen.size?" ("+chosen.size+")":"");
    undo.textContent=tr("Undo last batch","최근 정리 되돌리기");undo.disabled=busy || !dataState?.history || dataState.history.undone;
    selection.textContent=tr("Selected: ","선택 ")+chosen.size+tr(" · preview only until applied","개 · 적용 전까지 변경되지 않아요");
    const p=dataState?.plan;
    status.textContent=!p?tr("Start with metadata analysis. No model call is needed.","메타데이터 분석부터 시작하세요. 모델 호출 없이 후보를 찾습니다."):
      p.expired?tr("Preview expired · analyze again","미리보기 만료 · 다시 분석하세요"):
      p.state==="applied"?tr("Applied. You can undo this batch below.","적용했어요. 아래에서 이번 정리를 되돌릴 수 있어요."):
      p.state==="undone"?tr("Restored. Analyze again for a new preview.","되돌렸어요. 새 정리는 후보 찾기부터 시작하세요."):
      p.items.length+tr(" candidates · ","개 후보 · ")+p.project_count+tr(" projects scanned","개 프로젝트 확인");
    const ai=p?.ai_state;
    aiStatus.textContent=ai==="running"?tr("One local model call in progress…","로컬 모델이 1회 분석 중이에요…"):
      ai==="completed"?tr("AI advice only. It cannot add actions or apply changes.","AI 의견이에요. 새 작업을 추가하거나 변경을 적용하지 않습니다."):
      ai==="failed"?(p.ai.error || tr("AI failed. Metadata candidates remain available.","AI 분석 실패. 메타데이터 후보는 계속 사용할 수 있어요.")):
      ai==="interrupted"?tr("AI was interrupted. Retry advice for these candidates; your selection is kept.","AI 분석이 중단됐어요. 선택한 후보는 유지됩니다. AI 설명을 다시 시도하세요."):
      modelError || tr("Only candidate titles and metadata reasons go to local Ollama (up to 12 candidates).","후보 제목과 메타데이터 기반 이유만 로컬 Ollama에 전달합니다. 최대 12개 후보를 설명해요.");
  }
  function render(force=false){
    labels();
    const p=dataState?.plan,key=JSON.stringify([p,scope,korean,busy]);if(!force && key===renderKey)return;renderKey=key;
    const focused=document.activeElement?.dataset.candidate;
    const suggestions=new Map((p?.ai?.suggestions||[]).map(i=>[i.id,i]));
    const items=(p?.items||[]).filter(i=>scope==="all" || catalogKinds.has(i.kind)===(scope==="catalog"));
    const kindNames={group:tr("Group","묶기"),archive:tr("Archive","보관"),duplicates:tr("Duplicate memory","중복 기억"),task:tr("Review task","작업 점검"),conversations:tr("Conversation memory","대화 기억")};
    list.replaceChildren(...items.map(item=>{
      const article=node("article","organize-item"),row=node("div","organize-item-head"),h=node("h3","",item.title);
      const badge=node("span","organize-kind",kindNames[item.kind]||item.kind);row.append(badge);
      if(item.applicable){
        const label=node("label","organize-choice"),check=node("input");check.type="checkbox";check.dataset.candidate=item.id;check.checked=chosen.has(item.id);check.disabled=busy || !isReady();
        check.onchange=()=>{check.checked?chosen.add(item.id):chosen.delete(item.id);labels();};label.append(check,h);row.append(label);
      }else row.append(h,node("span","organize-help",tr("Review only","검토 필요")));
      article.append(row,node("p","organize-reason",item.reason));
      if(item.members.length){const details=node("details"),summary=node("summary","",tr("Affected items: ","대상 ")+item.members.length);details.append(summary);
        for(const member of item.members)details.append(node("p","organize-path",member.name+"\n"+member.key));article.append(details);}
      const advice=suggestions.get(item.id);
      if(advice){const priority={high:tr("High","높음"),normal:tr("Normal","보통"),low:tr("Low","낮음")}[advice.priority];article.append(node("p","organize-advice",tr("AI priority: ","AI 우선순위: ")+priority+" · "+advice.reason));}
      if(!item.applicable){const review=node("button","qa-button",item.kind==="task"?tr("Open task review","작업 검토 열기"):tr("Open project memory","프로젝트 기억 열기"));review.type="button";
        review.onclick=()=>{dialog.close();if(item.kind==="task")el("view-qa").click();else document.dispatchEvent(new Event("studio-open-memory"));};article.append(review);}
      return article;
    }));
    if(!items.length)list.append(node("p","organize-empty",p?tr("No candidates in this view. Existing groups and pinned items are respected.","이 범위에 정리 후보가 없어요. 기존 직접 설정과 고정 항목을 존중합니다."):tr("Find candidates to preview what would change.","정리 후보 찾기를 누르면 변경 내용과 근거를 미리 볼 수 있어요.")));
    if(focused)list.querySelector('[data-candidate="'+CSS.escape(focused)+'"]')?.focus({preventScroll:true});
  }
  async function refresh(){
    const ticket=++version;
    try{const result=await api.read(api.token,"organize/status");if(ticket!==version)return;dataState=result;render();}
    catch(err){error.textContent=err.message||String(err);}
    clearTimeout(poll);if(dialog.open && dataState?.plan?.ai_state==="running")poll=setTimeout(refresh,2000);
  }
  async function mutate(action,body){
    busy=true;error.textContent="";render();
    try{const result=await api.write(api.token,action,body);if(action==="organize/preview")dataState=result;if(action!=="organize/advise")chosen.clear();await refresh();
      if(action==="organize/apply" || action==="organize/undo")document.dispatchEvent(new Event("studio-chat-refresh"));}
    catch(err){error.textContent=err.message||String(err);}finally{busy=false;render();}
  }
  scan.onclick=()=>mutate("organize/preview",{});
  apply.onclick=()=>mutate("organize/apply",{plan:dataState.plan.id,selected:[...chosen]});
  undo.onclick=()=>mutate("organize/undo",{change:dataState.history.id});
  ask.onclick=()=>mutate("organize/advise",{plan:dataState.plan.id,model:model.value});
  model.onchange=labels;
  for(const [button,id] of [[all,"all"],[catalog,"catalog"],[memory,"memory"]])button.onclick=()=>{scope=id;render();};
  async function open(){
    if(!data.projectKey)return;
    returnFocus=document.activeElement;
    for(const d of document.querySelectorAll("dialog[open]"))if(d!==dialog)d.close();
    error.textContent="";chosen.clear();dialog.showModal();labels();scan.focus();await refresh();
    try{const result=await api.read(api.token,"memory/models");model.replaceChildren(Object.assign(document.createElement("option"),{value:"",textContent:tr("Select a local model","로컬 모델 선택")}));
      for(const name of result.models)model.append(Object.assign(document.createElement("option"),{value:name,textContent:name}));modelError=result.error||"";}
    catch(err){modelError=err.message||String(err);}labels();
  }
  trigger.onclick=open;document.addEventListener("studio-open-organize",open);
  dialog.onclose=()=>{clearTimeout(poll);version++;(returnFocus?.isConnected && !returnFocus.closest("dialog:not([open])")?returnFocus:el("studio-project-picker"))?.focus();};
  document.addEventListener("memdex-state",labels);el("language").addEventListener("click",()=>render(true));
  window.addEventListener("pagehide",()=>clearTimeout(poll));labels();
})();
