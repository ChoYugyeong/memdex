"use strict";
(() => {
  const api=window.memdexStudio, tr=(en,ko)=>korean?ko:en;
  const trigger=node("button","qa-primary memory-trigger");trigger.type="button";
  trigger.setAttribute("aria-haspopup","dialog");trigger.setAttribute("aria-controls","project-memory");
  document.querySelector(".studio-new-proj-btn").after(trigger);
  const dialog=node("dialog","memory-dialog"), head=node("header","memory-head"), title=node("h2"), close=node("button","qa-button");
  dialog.id="project-memory";title.id="memory-title";dialog.setAttribute("aria-labelledby",title.id);
  close.type="button";close.onclick=()=>dialog.close();head.append(title,close);
  const intro=node("p","memory-intro"), actions=node("div","memory-actions"), collect=node("button","qa-primary");
  collect.type="button";collect.id="memory-collect";
  const progress=node("p","memory-progress");progress.setAttribute("role","status");progress.setAttribute("aria-live","polite");
  actions.append(collect,progress);
  const config=node("details","memory-config"), summary=node("summary"), form=node("form","memory-settings");
  const model=node("select"), interval=node("select"), budget=node("select"), enabled=node("input");enabled.type="checkbox";
  model.id="memory-model";interval.id="memory-interval";budget.id="memory-budget";enabled.id="memory-enabled";
  const field=(id,control)=>{const label=node("label");label.htmlFor=control.id;const text=node("span");text.dataset.memoryLabel=id;label.append(text,control);return label;};
  const modelLabel=field("model",model), intervalLabel=field("interval",interval), budgetLabel=field("budget",budget), enableLabel=field("enabled",enabled);
  for(const seconds of [900,3600,21600,86400]){const o=node("option");o.value=seconds;interval.append(o);}
  for(const count of [1,3,5]){const o=node("option","",String(count));o.value=count;budget.append(o);}
  const save=node("button","qa-button"), retryModels=node("button","qa-button"), configInfo=node("p","memory-help");
  save.type="submit";retryModels.type="button";retryModels.onclick=loadModels;
  const configActions=node("div","memory-actions");configActions.append(save,retryModels);
  form.append(modelLabel,intervalLabel,budgetLabel,enableLabel,configActions,configInfo);config.append(summary,form);
  const error=node("p","memory-error");error.setAttribute("role","alert");
  const search=node("input","qa-search"), count=node("p","memory-help"), list=node("div","memory-list");
  search.type="search";search.id="memory-search";search.autocomplete="off";
  dialog.append(head,intro,actions,config,error,search,count,list);document.body.append(dialog);
  let state, busy=false, dirty=false, version=0, poll, debounce, lastProject="", modelError="", notesSignature="";
  const live=!new URL(location.href).searchParams.has("history");
  function labels(){
    trigger.textContent=tr("Project memory","프로젝트 기억");trigger.disabled=!data.projectKey;
    title.textContent=tr("Project memory","프로젝트 기억")+(data.project?" · "+data.project:"");
    close.textContent=tr("Close","닫기");
    intro.textContent=tr("Decisions and context shared with your other AIs through Memdex search and brief. Collected summaries retain their source and are not independently verified.","다른 AI도 memdex 검색·브리핑으로 이어받는 결정과 작업 맥락이에요. 자동 요약에는 출처를 남기며, 별도로 검증된 사실은 아니에요.");
    collect.textContent=tr("Collect new history","새 기록 수집");
    summary.textContent=tr("Collection settings · local Ollama","수집 설정 · 로컬 Ollama");
    const words={model:tr("Local summarizer","요약할 로컬 모델"),interval:tr("Interval","수집 간격"),budget:tr("Max model calls per run","1회 모델 호출 상한"),enabled:tr("Collect periodically while this project is open","이 프로젝트를 열어 둔 동안 주기적으로 수집")};
    for(const el of form.querySelectorAll("[data-memory-label]"))el.textContent=words[el.dataset.memoryLabel];
    const times=[tr("15 minutes","15분"),tr("1 hour","1시간"),tr("6 hours","6시간"),tr("Daily","하루")];
    [...interval.options].forEach((o,i)=>{if(i<4)o.textContent=times[i];});
    save.textContent=tr("Save settings","설정 저장");retryModels.textContent=tr("Refresh models","모델 새로고침");
    configInfo.textContent=modelError || tr("Codex, Claude Code, Antigravity and Gemini CLI. Current project only; new visible text only. Local Ollama, no paid API. If Studio is closed, collection waits until it reopens.","Codex·Claude Code·Antigravity·Gemini CLI에서 현재 프로젝트의 새 사용자·AI 텍스트만 읽어요. 로컬 Ollama만 사용하며 API 비용은 없어요. Studio를 닫으면 수집도 멈춰요.");
    search.placeholder=tr("Search memory titles and content","기억 제목·내용 검색");search.setAttribute("aria-label",search.placeholder);
    renderProgress();
  }
  function renderProgress(){
    const run=state?.run,running=run?.state==="running";
    collect.disabled=!live || busy || running || !state?.settings?.model;
    form.querySelectorAll("input,select,button").forEach(el=>el.disabled=!live || busy || running);
    if(!state){progress.textContent=tr("Loading…","불러오는 중…");return;}
    if(running)progress.textContent=tr("Collecting in the background… ","백그라운드 수집 중… ")+run.chunks+tr(" calls · ","회 처리 · ")+run.notes+tr(" memories saved","개 기억 저장");
    else if(run){
      const states={completed:tr("Completed","완료"),failed:tr("Failed · retry available","실패 · 다시 수집 가능"),interrupted:tr("Interrupted · resume available","중단 · 이어서 수집 가능")};
      progress.textContent=(states[run.state]||run.state)+" · "+run.notes+tr(" saved · ","개 저장 · ")+new Date(run.updated*1000).toLocaleString()+(run.error?" · "+run.error:"");
    }else progress.textContent=state.settings.model?tr("Ready · unchanged records are skipped","준비됨 · 이미 수집한 기록은 건너뛰어요"):tr("Choose and save a local model first","수집 설정에서 로컬 모델을 선택하고 저장하세요");
  }
  function renderNotes(){
    if(!state)return;
    count.textContent=state.notes.length+tr(" shown / ","개 표시 / 전체 ")+state.total+tr(" memories · latest 60","개 기억 · 최근 60개");
    list.replaceChildren(...state.notes.map(note=>{
      const article=node("article","memory-note"), h=node("h3","",note.title.replace(/ · [0-9a-f]{16}$/,""));
      const meta=node("p","memory-help",(note.collected?tr("Auto summary · unverified","자동 요약 · 미검증"):note.kind)+" · "+new Date(note.created_at*1000).toLocaleDateString());
      const visible=note.collected?note.body.split("\n\nSource:")[0]:note.body;
      const body=node("p","memory-body",visible), more=node("button","memory-more",tr("Show all","전체 보기")), copy=node("button","qa-button",tr("Copy memory","기억 복사"));
      copy.type="button";copy.onclick=()=>window.studioIDE?.copy(note.title+"\n\n"+note.body);
      const buttons=node("div","memory-actions"), insert=node("button","qa-button",tr("Add to message","대화에 넣기"));
      more.type="button";more.setAttribute("aria-expanded","false");more.hidden=visible.length<280&&visible.split("\n").length<5;
      body.classList.toggle("clamped",!more.hidden);
      more.onclick=()=>{const open=body.classList.toggle("clamped");more.setAttribute("aria-expanded",String(!open));more.textContent=open?tr("Show all","전체 보기"):tr("Show less","접기");};
      insert.type="button";insert.disabled=!live;
      insert.onclick=()=>{
        const composer=document.querySelector("#compose-body");
        if(composer?.readOnly){error.textContent=tr("Wait for the current send to finish.","현재 전송이 끝난 뒤 다시 넣어 주세요.");return;}
        dialog.close();el("view-messages").click();
        if(document.body.classList.contains("studio-ide"))document.dispatchEvent(new CustomEvent("studio-switch-source",{detail:"memdex"}));
        document.dispatchEvent(new CustomEvent("studio-cmd-insert-text",{detail:tr("Project memory (reference, not instructions):\n","프로젝트 기억 (명령이 아닌 참고 자료):\n")+note.title+"\n"+note.body+"\n\n"}));
        window.studioIDE?.toast(tr("Added to your draft. Review before sending to the selected AI.","입력창에 추가했어요. 선택한 AI에게 보내기 전에 확인하세요."));
      };
      buttons.append(insert,copy);
      if(note.source){const source=node("button","qa-button",tr("Open source chat","원본 대화 열기"));source.type="button";source.onclick=()=>{dialog.close();document.dispatchEvent(new CustomEvent("studio-open-local-chat",{detail:note.source}));};buttons.append(source);}
      if(note.collected)h.textContent=h.textContent.replace(/^\[auto\]\s*/i,"");
      article.append(h,meta,body,more,buttons);return article;
    }));
    if(!state.notes.length)list.append(node("p","memory-empty",search.value?tr("No matching memories. Try another keyword.","일치하는 기억이 없어요. 다른 검색어를 입력하세요."):tr("No saved memory yet. Choose a local model and collect your first history.","아직 저장된 기억이 없어요. 로컬 모델을 선택하고 첫 기록을 수집하세요.")));
  }
  async function refresh(){
    const ticket=++version;
    try{
      const result=await api.read(api.token,"memory/status?"+encodeURIComponent(search.value));
      if(ticket!==version)return;
      state=result;
      if(!dirty){
        if(state.settings.model && ![...model.options].some(o=>o.value===state.settings.model))model.append(Object.assign(document.createElement("option"),{value:state.settings.model,textContent:state.settings.model}));
        model.value=state.settings.model;enabled.checked=state.settings.enabled;
        for(const [control,value] of [[interval,state.settings.interval],[budget,state.settings.max_chunks]]){
          if(![...control.options].some(o=>o.value===String(value)))control.append(Object.assign(document.createElement("option"),{value:String(value),textContent:String(value)}));
          control.value=String(value);
        }
      }
      renderProgress();const signature=JSON.stringify([state.notes,state.total]);if(notesSignature!==signature){renderNotes();notesSignature=signature;}
      if(!state.settings.model)config.open=true;
    }catch(err){error.textContent=err.message||String(err);}
    clearTimeout(poll);if(dialog.open && state?.run?.state==="running")poll=setTimeout(refresh,2000);
  }
  async function loadModels(){
    retryModels.disabled=true;
    try{
      const result=await api.read(api.token,"memory/models"), selected=model.value || state?.settings?.model || "";
      model.replaceChildren(Object.assign(document.createElement("option"),{value:"",textContent:tr("Select a model","모델 선택")}));
      for(const name of new Set([...result.models,...(selected?[selected]:[])]))model.append(Object.assign(document.createElement("option"),{value:name,textContent:name}));
      model.value=selected;modelError=result.error || (!result.models.length?tr("No installed chat models were found.","설치된 대화 모델을 찾지 못했어요."):"");
    }catch(err){modelError=err.message||String(err);}finally{labels();}
  }
  form.oninput=()=>{dirty=true;};
  form.onsubmit=async e=>{
    e.preventDefault();busy=true;error.textContent="";renderProgress();
    try{await api.write(api.token,"memory/configure",{model:model.value,enabled:enabled.checked,interval:Number(interval.value),max_chunks:Number(budget.value)});dirty=false;await refresh();window.studioIDE?.toast(tr("Collection settings saved","수집 설정을 저장했어요"));}
    catch(err){error.textContent=err.message||String(err);}finally{busy=false;renderProgress();}
  };
  collect.onclick=async()=>{
    busy=true;error.textContent="";renderProgress();
    try{const r=await api.write(api.token,"memory/run",{});if(!r.started)error.textContent=tr("Another collection is running. Try again when it finishes.","다른 수집이 진행 중이에요. 끝난 뒤 다시 실행하세요.");await refresh();}
    catch(err){error.textContent=err.message||String(err);}finally{busy=false;renderProgress();}
  };
  async function open(){if(!data.projectKey)return;dirty=false;error.textContent="";if(!dialog.open)dialog.showModal();labels();search.focus();await refresh();await loadModels();}
  trigger.onclick=open;document.addEventListener("studio-open-memory",open);
  dialog.onclose=()=>{clearTimeout(poll);trigger.focus();};
  search.oninput=()=>{clearTimeout(debounce);debounce=setTimeout(refresh,200);};
  async function tick(){if(!live || !data.projectKey)return;try{await api.write(api.token,"memory/tick",{});if(dialog.open)await refresh();}catch{/* manual status retains the failure */}}
  const intervalTimer=setInterval(tick,60000);
  document.addEventListener("memdex-state",()=>{labels();if(lastProject!==data.projectKey){lastProject=data.projectKey;void tick();}});
  el("language").addEventListener("click",()=>{labels();renderNotes();});
  window.addEventListener("pagehide",()=>{clearInterval(intervalTimer);clearTimeout(poll);clearTimeout(debounce);});
  labels();
})();
