"use strict";
// Shared mode catalog comes from Python; presentation and per-run controls live here.
(() => {
  const labels = {direct:["Direct","일반 대화"],supervisor:["Supervisor","감독·분담"],roundtable:["Roundtable","동등 회의"],review:["Draft & review","작성·검토"]};
  const stages = {answer:["Answer","답변"],plan:["Plan & assign","계획·분담"],work:["Work","작업"],opinion:["Opinion","독립 의견"],discussion:["Peer review","상호 검토"],synthesis:["Summary","최종 정리"],draft:["Draft","초안"],review:["Review","검토"],revision:["Revision","수정 결과"]};
  const states = {queued:["Queued","대기"],pending:["Next","예정"],running:["Running","진행 중"],completed:["Complete","완료"],failed:["Failed","실패"],interrupted:["Interrupted","연결 끊김"],cancelled:["Stopped","중지됨"]};
  const word = pair => pair?.[korean ? 1 : 0] || "";
  const modeName = mode => word(labels[mode]);
  const stageName = stage => word(stages[stage]);
  function renderRun(message) {
    const run=message.collaboration, box=node("section","collaboration-run");
    box.dataset.attempt=String(run.attempt);
    box.setAttribute("aria-label",modeName(run.mode));
    const count=run.steps.filter(s=>s.state==="completed").length;
    const head=node("div","run-heading"), status=node("span","run-state",word(states[run.state]));
    status.dataset.state=run.state;
    head.append(node("strong","",modeName(run.mode)),status,node("span","run-count",`${count} / ${run.steps.length}`));
    const steps=node("ol","run-steps");
    for(const step of run.steps) {
      const row=node("li");row.dataset.state=step.state;
      const b=node(step.reply?"button":"span","run-step");
      b.append(node("span","step-number",String(step.position+1)),node("span","",stageName(step.stage)+" · "+modelName(step.actor)),node("small","",word(states[step.state])));
      if(step.reply){b.type="button";b.onclick=()=>{const entry=el("entry-"+step.reply);if(entry){const fold=entry.querySelector("details.step-body");if(fold)fold.open=true;entry.scrollIntoView({block:"start"});entry.tabIndex=-1;entry.focus({preventScroll:true});}};}
      row.append(b);steps.append(row);
    }
    box.append(head,steps);
    if(run.error)box.append(node("p","compose-error",run.error));
    const action = ["failed","interrupted"].includes(run.state) ? "retry" : ["queued","running"].includes(run.state) ? "cancel" : null;
    if(action){
      const b=node("button","qa-button",action==="retry" ? word(["Resume unfinished step","실패한 단계부터 재시도"]) : word(["Stop team","협업 중지"]));b.type="button";
      const info=node("span","run-feedback");info.setAttribute("role","status");
      b.onclick=async()=>{b.disabled=true;try{await window.memdexStudio.write(desktopSession,"collaboration/"+action,{id:message.id,attempt:run.attempt});await readThread(selected,false);void refresh();}catch(err){info.textContent=err.message;b.disabled=false;}};
      box.append(b,info);
      if(action==="retry"){
        const stop=node("button","qa-button",word(["End this pass","이번 협업 종료"]));stop.type="button";
        stop.onclick=async()=>{stop.disabled=true;try{await window.memdexStudio.write(desktopSession,"collaboration/cancel",{id:message.id,attempt:run.attempt});await readThread(selected,false);void refresh();}catch(err){info.textContent=err.message;stop.disabled=false;}};box.append(stop);
      }
      if(action==="cancel")box.append(node("small","run-help",word(["Stops after the in-flight call; its late reply is discarded.","진행 중인 호출은 끝날 수 있지만, 중지 후 답변과 다음 단계는 추가되지 않아요."])));
    }
    return box;
  }
  window.studioCollaboration={modeName,stageName,renderRun,labels};
})();
