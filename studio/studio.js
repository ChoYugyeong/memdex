"use strict";

// This script is served only by the desktop app's local protocol.
(() => {
  const api = window.memdexStudio;
  let groups = [], current, defaultParent = "", term, fit, attached = false, busy = false, cursor = 0, timer, generation = 0;
  const label = (en, ko) => korean ? ko : en;
  const toolbar = node("div", "studio-bar");
  const projectButton=node("button","project-trigger"), projectName=node("strong"), triggerLabel=node("span");
  projectButton.type="button";projectButton.id="studio-project-picker";
  projectButton.setAttribute("aria-haspopup","dialog");projectButton.setAttribute("aria-expanded","false");
  const icon=node("span","project-icon");icon.setAttribute("aria-hidden","true");
  projectButton.append(icon,triggerLabel,projectName);
  const newProjectBtn=node("button","studio-new-proj-btn"), newProjectDrawerBtn=node("button","qa-primary");
  newProjectBtn.type=newProjectDrawerBtn.type="button";
  const folder=node("button","qa-button"), toggle=node("button");
  const info=node("span","studio-counts"), notice=node("span","studio-notice");notice.setAttribute("role","status");
  toolbar.append(projectButton,newProjectBtn,info,notice,toggle);
  const drawer=node("dialog","project-drawer"), drawerTitle=node("h2"), drawerManageBtn=node("button","qa-button"), close=node("button","qa-button"),
        top=node("div","drawer-heading"), drawerHeadBtns=node("div","drawer-head-actions"), find=node("input","qa-search"), drawerTabs=node("div","drawer-tabs"),
        drawerDropBar=node("div","drawer-dropbar"), list=node("nav","drawer-projects"), drawerError=node("p","compose-error"), foot=node("div","drawer-footer");
  drawer.id="project-drawer";projectButton.setAttribute("aria-controls",drawer.id);
  drawerTitle.id="drawer-title";drawer.setAttribute("aria-labelledby",drawerTitle.id);
  drawerManageBtn.type=close.type="button";
  drawerHeadBtns.append(drawerManageBtn,close);
  find.type="search";find.id="drawer-search";top.append(drawerTitle,drawerHeadBtns);foot.append(newProjectDrawerBtn,folder);
  const dropNewGroup=node("div","drawer-dropzone"), dropUngroup=node("div","drawer-dropzone");
  drawerDropBar.append(dropNewGroup,dropUngroup); drawerDropBar.hidden=true;
  drawerError.setAttribute("role","alert");drawer.append(top,find,drawerTabs,drawerDropBar,list,drawerError,foot);document.body.append(drawer);
  const pinKey = "memdex.studio.pinnedProjects.v1";
  let pinnedProjects = new Set((() => { try { return JSON.parse(localStorage.getItem(pinKey)) || []; } catch { return []; } })());
  async function runProjectPref(body, toastMsg) {
    try {
      await api.projectPrefs(body);
      await catalog();
      if (drawer.open) drawProjects();
      if (settingsDlg?.open) renderSettingsBody();
      if (toastMsg) showToast(toastMsg);
    } catch (err) {
      error(err);
      showToast(err.message || String(err));
    }
  }
  async function togglePinProject(primaryKey) {
    if (pinnedProjects.has(primaryKey)) pinnedProjects.delete(primaryKey);
    else pinnedProjects.add(primaryKey);
    try { localStorage.setItem(pinKey, JSON.stringify([...pinnedProjects])); } catch {}
    await runProjectPref({ op: "toggle_pin", key: primaryKey },
      pinnedProjects.has(primaryKey) ? label("Pinned project ★", "즐겨찾기에 고정됨 ★") : label("Unpinned project", "즐겨찾기 해제됨"));
  }
  let names=new Map(), catalogRequest=0;
  let drawerFilter=(() => { try { return localStorage.getItem("memdex.studio.defaultDrawerFilter") || "active"; } catch { return "active"; } })();
  let draggedProj = null; // { keys: [...], singleKey: string, label: string }
  function clearProjDrag() {
    draggedProj = null;
    drawerDropBar.hidden = true;
    drawer.querySelectorAll(".drop-target,.dragging").forEach(el => el.classList.remove("drop-target", "dragging"));
  }
  dropNewGroup.ondragover = ev => { if (draggedProj) { ev.preventDefault(); dropNewGroup.classList.add("drop-target"); } };
  dropNewGroup.ondragleave = () => dropNewGroup.classList.remove("drop-target");
  dropNewGroup.ondrop = ev => {
    ev.preventDefault();
    const d = draggedProj; clearProjDrag();
    if (!d?.keys?.length) return;
    drawer.close();
    openSettingsModal("projects", { createSeed: d.keys });
  };
  dropUngroup.ondragover = ev => { if (draggedProj?.singleKey) { ev.preventDefault(); dropUngroup.classList.add("drop-target"); } };
  dropUngroup.ondragleave = () => dropUngroup.classList.remove("drop-target");
  dropUngroup.ondrop = ev => {
    ev.preventDefault();
    const d = draggedProj; clearProjDrag();
    if (!d?.singleKey) return;
    void runProjectPref({ op: "ungroup", key: d.singleKey }, label("Separated into solo project ✓", "단독 프로젝트로 분리됨 ✓"));
  };
  const clusterReasonLabel = r => ({
    "manual": label("Custom group", "직접 묶음"),
    "git-remote": label("Same Git remote", "Git 원격 동일"),
    "manifest": label("Same package", "패키지명 동일"),
    "name-family": label("Name family", "이름 계열"),
    "subfolder": label("Subfolder", "하위 폴더"),
    "path-match": label("Related path", "연관 경로"),
  })[r] || "";
  function buildProjectClusters() {
    const map = new Map();
    for (const g of groups) {
      const cid = g.cluster?.id || ("single:" + g.key);
      if (!map.has(cid)) {
        map.set(cid, {
          id: cid,
          name: g.cluster?.name || names.get(g.key) || g.name,
          primaryKey: g.cluster?.primary || g.key,
          reason: g.cluster?.reason || "single",
          manual: Boolean(g.cluster?.manual),
          color: g.cluster?.color || "",
          dbPinned: Boolean(g.cluster?.pinned),
          members: [],
        });
      }
      map.get(cid).members.push(g);
    }
    const clusters = [];
    for (const c of map.values()) {
      const primary = c.members.find(m => m.key === c.primaryKey) || c.members[0];
      const hasActive = c.members.some(m => !m.meta || m.meta.category === "active" || m.meta.category === "workspace");
      const allTemp = c.members.every(m => m.meta?.category === "temp" || m.meta?.category === "archived");
      const totalMsg = c.members.reduce((s, m) => s + (m.messages || 0), 0);
      const totalTasks = c.members.reduce((s, m) => s + (m.tasks || 0), 0);
      const totalIde = c.members.reduce((s, m) => s + (m.codex || 0) + (m.claude || 0) + (m.antigravity || 0) + (m.gemini || 0), 0);
      const maxSeen = Math.max(...c.members.map(m => m.seen || 0));
      const stack = [...new Set(c.members.flatMap(m => m.meta?.stack || []))].slice(0, 3);
      const gitRemote = primary.meta?.gitRemote || c.members.find(m => m.meta?.gitRemote)?.meta?.gitRemote || "";
      clusters.push({
        ...c, primary, totalMsg, totalTasks, totalIde, maxSeen, stack, gitRemote,
        pinned: c.dbPinned || pinnedProjects.has(primary.key),
        bucket: allTemp ? "temp" : (hasActive ? "active" : "temp"),
      });
    }
    return clusters.sort((a, b) => (Number(b.pinned) - Number(a.pinned)) || (b.maxSeen - a.maxSeen) || a.name.localeCompare(b.name));
  }
  function drawProjects() {
    const focused=document.activeElement?.dataset.drawerKey;
    const query=find.value.trim().toLocaleLowerCase();
    const allClusters = buildProjectClusters();
    const activeCount = allClusters.filter(c => c.bucket === "active").length;
    const tempCount = allClusters.filter(c => c.bucket === "temp").length;
    dropNewGroup.textContent = label("+ Drop here to create custom group", "+ 여기에 놓아 새 그룹 만들기");
    dropUngroup.textContent = label("✂ Drop here to separate", "✂ 여기에 놓아 단독 분리");
    drawerTabs.replaceChildren(...[
      ["active", label("Active", "활성 프로젝트"), activeCount],
      ["all", label("All", "전체"), allClusters.length],
      ["temp", label("Temp & Archive", "임시·보관"), tempCount],
    ].map(([id, text, cnt]) => {
      const b = node("button", "drawer-tab"); b.type = "button";
      b.setAttribute("aria-pressed", String(drawerFilter === id));
      b.append(document.createTextNode(text + " "), node("span", "drawer-tab-count", String(cnt)));
      b.onclick = () => { drawerFilter = id; drawProjects(); };
      return b;
    }));
    const visibleClusters = allClusters.filter(c => {
      if (!query && drawerFilter === "active" && c.bucket !== "active" && !c.members.some(m => m.key === current?.key)) return false;
      if (!query && drawerFilter === "temp" && c.bucket !== "temp") return false;
      if (!query) return true;
      const hay = [
        c.name, c.gitRemote, ...c.stack,
        ...c.members.flatMap(m => [m.name, m.key, m.meta?.manifest || "", ...(m.checkouts || [])]),
      ].join(" ").toLocaleLowerCase();
      return hay.includes(query);
    });
    list.replaceChildren(...visibleClusters.map(c => {
      const g = c.primary;
      const row = node("div", "drawer-item" + (c.members.length > 1 || c.manual ? " drawer-cluster" : ""));
      if (c.color) row.dataset.color = c.color;
      const item = node("button", "drawer-row");
      const containsCurrent = c.members.some(m => m.key === current?.key);
      const activePrimary = g.key === current?.key;
      item.type = "button"; item.dataset.drawerKey = g.key; item.draggable = true;
      item.title = [g.key, c.gitRemote ? "Git: " + c.gitRemote : "", g.meta?.manifest ? "Pkg: " + g.meta.manifest : "",
        label("Drag onto another project to group together · Right-click for group options", "다른 프로젝트 위로 드래그하면 하나로 묶여요 · 우클릭으로 묶음/분리 설정")].filter(Boolean).join("\n");
      if (containsCurrent) item.setAttribute("aria-current", "page");
      item.ondragstart = ev => {
        draggedProj = { keys: c.members.map(m => m.key), singleKey: g.key, label: c.name };
        ev.dataTransfer?.setData("text/plain", g.key);
        row.classList.add("dragging");
        drawerDropBar.hidden = false;
      };
      item.ondragend = clearProjDrag;
      row.ondragover = ev => {
        if (!draggedProj) return;
        const targetSet = new Set(c.members.map(m => m.key));
        if (draggedProj.keys.every(k => targetSet.has(k))) return;
        ev.preventDefault(); row.classList.add("drop-target");
      };
      row.ondragleave = ev => { if (!row.contains(ev.relatedTarget)) row.classList.remove("drop-target"); };
      row.ondrop = ev => {
        row.classList.remove("drop-target");
        const d = draggedProj; clearProjDrag();
        if (!d?.keys?.length) return;
        const targetKeys = c.members.map(m => m.key);
        if (d.keys.every(k => targetKeys.includes(k))) return;
        ev.preventDefault();
        void runProjectPref(
          { op: "merge", sources: d.keys, targets: targetKeys, name: c.name },
          label("Grouped into " + c.name + " ✓", c.name + " 그룹으로 묶었어요 ✓")
        );
      };
      const head = node("div", "drawer-row-head");
      const headLeft = node("div", "drawer-row-title-wrap");
      const pinBtn = node("span", "drawer-pin" + (c.pinned ? " on" : ""), c.pinned ? "★" : "☆");
      pinBtn.setAttribute("role", "button");
      pinBtn.tabIndex = 0;
      pinBtn.title = c.pinned ? label("Unpin favorite", "즐겨찾기 해제") : label("Pin to top", "상단 즐겨찾기 고정");
      pinBtn.onclick = ev => { ev.stopPropagation(); void togglePinProject(g.key); };
      pinBtn.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); ev.stopPropagation(); void togglePinProject(g.key); } };
      headLeft.append(pinBtn);
      if (c.color) { const dot = node("span", "cluster-color-dot"); dot.dataset.color = c.color; headLeft.append(dot); }
      headLeft.append(node("strong", "", c.name));
      head.append(headLeft);
      if (c.manual) {
        head.append(node("span", "cluster-badge manual", label(c.members.length + " custom", c.members.length + "개 직접 묶음")));
      } else if (c.members.length > 1) {
        head.append(node("span", "cluster-badge", label(c.members.length + " grouped", c.members.length + "개 묶음")));
      } else if (g.meta?.category === "workspace") {
        head.append(node("span", "cluster-badge muted", label("Workspace", "루트 폴더")));
      } else if (g.meta?.category === "temp") {
        head.append(node("span", "cluster-badge muted", label("Temp", "임시")));
      }
      const metaRow = node("div", "drawer-meta-line");
      metaRow.append(node("span", "drawer-meta", "Memdex " + c.totalMsg + (c.totalTasks ? " · " + label("Tasks ", "작업 ") + c.totalTasks : "") + " · IDE " + c.totalIde));
      if (c.stack.length) {
        const chips = node("span", "drawer-stacks");
        for (const st of c.stack) chips.append(node("span", "stack-chip", st));
        metaRow.append(chips);
      }
      item.append(head, metaRow);
      item.onclick = () => activePrimary ? drawer.close() : switchTo(g.key);
      item.oncontextmenu = ev => {
        ev.preventDefault();
        const isHiddenTemp = c.bucket === "temp";
        openContextMenu(ev.clientX, ev.clientY, [
          { label: label("Open project", "프로젝트 열기"), run: () => activePrimary ? drawer.close() : switchTo(g.key) },
          { label: c.pinned ? label("Unpin favorite", "즐겨찾기 해제") : label("Pin to favorites ★", "즐겨찾기에 고정 ★"), run: () => void togglePinProject(g.key) },
          { type: "sep" },
          c.manual
            ? { label: label("Edit custom group (name/color/items)…", "묶음 이름·색상·구성 편집…"), run: () => { drawer.close(); openSettingsModal("projects", { editGroupId: c.id }); } }
            : { label: label("Group with other projects…", "다른 프로젝트와 묶기…"), run: () => { drawer.close(); openSettingsModal("projects", { createSeed: c.members.map(m => m.key) }); } },
          c.manual
            ? { label: label("Dissolve custom group", "직접 묶음 해체 (자동 복원)"), run: () => void runProjectPref({ op: "delete_group", id: c.id }, label("Group dissolved ✓", "묶음이 해체되었어요 ✓")) }
            : null,
          !c.manual && c.members.length > 1
            ? { label: label("Separate primary project out", "대표 프로젝트 단독 분리"), run: () => void runProjectPref({ op: "ungroup", key: g.key }, label("Separated ✓", "단독 분리됨 ✓")) }
            : null,
          g.meta?.ungrouped
            ? { label: label("Restore automatic grouping", "자동 묶음으로 복원"), run: () => void runProjectPref({ op: "restore_auto", key: g.key }, label("Restored auto-grouping ✓", "자동 묶음 복원됨 ✓")) }
            : null,
          { label: isHiddenTemp ? label("Move to Active projects", "활성 프로젝트로 복원") : label("Hide in Temp & Archive", "임시·보관으로 숨기기"),
            run: () => void runProjectPref({ op: "set_bucket", keys: c.members.map(m => m.key), bucket: isHiddenTemp ? "active" : "temp" },
              isHiddenTemp ? label("Moved to Active ✓", "활성 프로젝트로 이동됨 ✓") : label("Hidden in Temp & Archive ✓", "임시·보관으로 이동됨 ✓")) },
          { type: "sep" },
          { label: label("Copy folder path", "폴더 경로 복사"), run: () => copyClip(g.checkouts?.[0] || g.key) },
          c.gitRemote ? { label: label("Copy Git remote", "Git 원격 주소 복사"), run: () => copyClip(c.gitRemote) } : null,
        ]);
      };
      row.append(item);
      if (c.members.length > 1) {
        const sub = node("details", "drawer-folders drawer-variants");
        sub.open = (containsCurrent && !activePrimary) || Boolean(query);
        const reasonTxt = clusterReasonLabel(c.reason);
        sub.append(node("summary", "", label("Grouped projects (" + c.members.length + ")", "묶인 프로젝트 " + c.members.length + "개") + (reasonTxt ? " · " + reasonTxt : "")));
        const ordered = [...c.members].sort((a, b) => (a.key === g.key ? -1 : b.key === g.key ? 1 : (b.seen || 0) - (a.seen || 0)));
        for (const m of ordered) {
          const isCur = m.key === current?.key;
          const ideN = (m.codex || 0) + (m.claude || 0) + (m.antigravity || 0) + (m.gemini || 0);
          const vBtn = node("button", "drawer-path drawer-variant");
          vBtn.type = "button"; vBtn.title = m.key; vBtn.dataset.drawerKey = "var|" + m.key; vBtn.draggable = true;
          if (isCur) vBtn.setAttribute("aria-current", "location");
          vBtn.ondragstart = ev => {
            ev.stopPropagation();
            draggedProj = { keys: [m.key], singleKey: m.key, label: names.get(m.key) || m.name };
            ev.dataTransfer?.setData("text/plain", m.key);
            vBtn.classList.add("dragging");
            drawerDropBar.hidden = false;
          };
          vBtn.ondragend = clearProjDrag;
          const vTop = node("span", "drawer-variant-name", (m.key === g.key ? "★ " : "") + (names.get(m.key) || m.name));
          const vSub = node("small", "drawer-variant-meta",
            (m.meta?.exists === false ? label("History only · ", "기록만 · ") : "") +
            "Memdex " + (m.messages || 0) + " · IDE " + ideN + " · " + m.key);
          vBtn.append(vTop, vSub);
          vBtn.onclick = () => isCur ? drawer.close() : switchTo(m.key);
          vBtn.oncontextmenu = ev => {
            ev.preventDefault(); ev.stopPropagation();
            openContextMenu(ev.clientX, ev.clientY, [
              { label: label("Open this project", "이 프로젝트 열기"), run: () => isCur ? drawer.close() : switchTo(m.key) },
              { label: label("Separate out of group", "이 항목만 그룹에서 빼기 (단독)"), run: () => void runProjectPref({ op: "ungroup", key: m.key }, label("Separated ✓", "그룹에서 분리됨 ✓")) },
              { label: label("Move to another group…", "다른 그룹으로 이동…"), run: () => { drawer.close(); openSettingsModal("projects", { createSeed: [m.key] }); } },
              { type: "sep" },
              { label: label("Copy folder path", "폴더 경로 복사"), run: () => copyClip(m.checkouts?.[0] || m.key) },
            ]);
          };
          sub.append(vBtn);
        }
        row.append(sub);
      }
      const activeMember = c.members.find(m => m.key === current?.key);
      if (activeMember && activeMember.checkouts.length > 1) {
        const folds=node("details","drawer-folders"),summary=node("summary","",label("Working folders","작업 폴더")+" ("+activeMember.checkouts.length+")");
        folds.open=expandedFolders;folds.ontoggle=()=>{if(folds.isConnected)expandedFolders=folds.open;};
        folds.append(summary);
        for(const path of activeMember.checkouts){
          const loc=node("button","drawer-path",path);loc.type="button";loc.title=path;loc.dataset.drawerKey=activeMember.key+"|"+path;
          if(path===current.folder)loc.setAttribute("aria-current","location");
          loc.onclick=()=>path===current.folder ? drawer.close() : switchTo(activeMember.key,path);folds.append(loc);
        }
        row.append(folds);
      }
      return row;
    }));
    if(!visibleClusters.length)list.append(node("p","empty",query ? label("No matching projects.","검색 결과가 없어요.") : label("Open a project folder to begin.","프로젝트 폴더를 열어 시작하세요.")));
    if(focused)Array.from(list.querySelectorAll("[data-drawer-key]")).find(b=>b.dataset.drawerKey===focused)?.focus({preventScroll:true});
  }
  let expandedFolders=false;
  projectButton.onclick=()=>{find.value="";drawerError.textContent="";drawProjects();if(!drawer.open)drawer.showModal();projectButton.setAttribute("aria-expanded","true");find.focus();};
  close.onclick=()=>drawer.close();drawer.onclose=()=>{projectButton.setAttribute("aria-expanded","false");if(!document.querySelector("dialog[open]"))projectButton.focus({preventScroll:true});};
  drawer.onclick=e=>{if(e.target===drawer){const b=drawer.getBoundingClientRect();if(e.clientX>b.right||e.clientX<b.left||e.clientY<b.top||e.clientY>b.bottom)drawer.close();}};
  find.oninput=drawProjects;
  document.querySelector(".brand").append(node("span","studio-product","Studio"));
  document.querySelector(".appbar").after(toolbar);
  const panel = node("section", "studio-terminal");
  panel.hidden = true;
  const termResize = node("div", "term-resize");
  termResize.setAttribute("role", "separator");
  termResize.setAttribute("aria-orientation", "horizontal");
  const host = node("div", "studio-terminal-host");
  panel.append(termResize, host);
  document.querySelector("footer").before(panel);
  toggle.setAttribute("aria-expanded", "false");

  // IDE controls: Theme toggle (Studio Light / Ledger Dark), Sidebar toggle (Ctrl+B), Skills (Ctrl+Shift+S), Settings (Ctrl+,), Command Palette (Ctrl+K)
  const themeBtn = node("button", "studio-tool-btn"); themeBtn.type = "button";
  const skillsBtn = node("button", "studio-skills-btn"); skillsBtn.type = "button";
  const settingsBtn = node("button", "studio-settings-btn"); settingsBtn.type = "button";
  const paletteBtn = node("button", "studio-palette-trigger"); paletteBtn.type = "button";
  const sidebarBtn = node("button", "studio-sidebar-btn"); sidebarBtn.type = "button";
  toolbar.prepend(sidebarBtn);
  toggle.before(skillsBtn, settingsBtn, paletteBtn);
  const appbar=document.querySelector(".appbar"), appTools=appbar.querySelector(".tools");
  const toolsButton=node("button","studio-tools-trigger");
  toolsButton.type="button";
  toolbar.id="studio-tools-panel";
  toolbar.setAttribute("popover","auto");
  toolsButton.setAttribute("popovertarget",toolbar.id);
  toolbar.addEventListener("click",event=>{
    if(event.target.closest("button") && toolbar.matches(":popover-open"))toolbar.hidePopover();
  },true);
  appbar.querySelector(".view-switch").before(sidebarBtn,projectButton);
  const switches = node("div","studio-tools-divider",label("Switches","전환"));
  switches.setAttribute("role","separator");
  toolbar.append(switches,themeBtn,el("pause"),el("language"));
  appTools.append(paletteBtn,toolsButton);
  appbar.after(notice);
  document.addEventListener("DOMContentLoaded", () => {
    const panels = document.querySelector(".mobile-nav");
    const sources = document.querySelector(".chat-sources");
    if (!sources) return;
    const navigation = node("div", "conversation-navigation");
    panels.before(navigation);
    navigation.append(panels, sources);
  }, {once:true});

  // Persisted UI appearance preferences (font scale & compact density)
  let fontScale = (() => { try { return localStorage.getItem("memdex.studio.fontScale") || "100"; } catch { return "100"; } })();
  let compactMode = (() => { try { return localStorage.getItem("memdex.studio.compact") === "1"; } catch { return false; } })();
  function applyUiPrefs() {
    document.documentElement.dataset.fontScale = fontScale;
    document.body.classList.toggle("compact-mode", compactMode);
    try {
      localStorage.setItem("memdex.studio.fontScale", fontScale);
      localStorage.setItem("memdex.studio.compact", compactMode ? "1" : "0");
    } catch {}
  }
  applyUiPrefs();

  function applyTheme(next) {
    const dark = next === "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    try { localStorage.setItem("memdex.studio.theme", dark ? "dark" : "light"); } catch {}
    if (term) {
      term.options.theme = dark
        ? { background: "#0e1a1c", foreground: "#ece5d6", cursor: "#f0b03f" }
        : { background: "#192436", foreground: "#f1f4fb", cursor: "#f3bc60" };
    }
    labels();
  }
  const savedTheme = (() => { try { return localStorage.getItem("memdex.studio.theme"); } catch { return null; } })();
  if (savedTheme === "dark") document.documentElement.dataset.theme = "dark";
  themeBtn.onclick = () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

  let sidebarCollapsed = (() => { try { return localStorage.getItem("memdex.studio.sidebar.v2") !== "0"; } catch { return true; } })();
  function applySidebar() {
    document.body.classList.toggle("sidebar-collapsed", sidebarCollapsed);
    sidebarBtn.setAttribute("aria-pressed", String(!sidebarCollapsed));
    try { localStorage.setItem("memdex.studio.sidebar.v2", sidebarCollapsed ? "1" : "0"); } catch {}
  }
  sidebarBtn.onclick = () => { sidebarCollapsed = !sidebarCollapsed; applySidebar(); };
  applySidebar();

  // Resizable split panes, Task Tree / AI Sessions horizontal splitter, QA splitter & terminal height (persisted locally; double-click resets)
  const mainWs = el("message-workspace"), qaWs = el("qa-workspace"), qaControls = el("qa-controls");
  const explorerContent = mainWs.querySelector(".explorer-content");
  const explorerSections = [...(explorerContent?.querySelectorAll(":scope > section") || [])];
  const tasksSection = explorerSections[0] || null, sessionsSection = explorerSections[1] || null;
  const layoutKey = "memdex.studio.layout.v1";
  let layout = (() => { try { return JSON.parse(localStorage.getItem(layoutKey)) || {}; } catch { return {}; } })();
  function applyLayout() {
    if (layout.explorer) mainWs.style.setProperty("--explorer-w", layout.explorer + "px");
    else mainWs.style.removeProperty("--explorer-w");
    if (layout.feed) mainWs.style.setProperty("--feed-w", layout.feed + "px");
    else mainWs.style.removeProperty("--feed-w");
    if (layout.tasksH && explorerContent) explorerContent.style.setProperty("--tasks-h", layout.tasksH + "px");
    else explorerContent?.style.removeProperty("--tasks-h");
    if (layout.qa) qaWs?.style.setProperty("--qa-w", layout.qa + "px");
    else qaWs?.style.removeProperty("--qa-w");
    if (layout.ideList) mainWs.style.setProperty("--ide-list-w", layout.ideList + "px");
    else mainWs.style.removeProperty("--ide-list-w");
    if (layout.termH) panel.style.height = layout.termH + "px";
    else panel.style.removeProperty("height");
  }
  function saveLayout() { try { localStorage.setItem(layoutKey, JSON.stringify(layout)); } catch {} }
  function installSplitter(paneEl, prop, min, max) {
    const handle = node("div", "pane-splitter");
    handle.setAttribute("role", "separator"); handle.setAttribute("aria-orientation", "vertical");
    handle.tabIndex=0;
    handle.setAttribute("aria-label",label("Pane width: arrow keys resize, Enter resets","패널 너비: 방향키로 조절, Enter로 초기화"));
    handle.title = label("Drag to resize · Double-click to reset", "드래그해 크기 조절 · 더블클릭해 초기화");
    paneEl.append(handle);
    handle.ondblclick = () => { delete layout[prop]; applyLayout(); saveLayout(); };
    handle.onkeydown=e=>{
      if(e.key==="Enter"){e.preventDefault();handle.ondblclick();}
      if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
      e.preventDefault();layout[prop]=Math.max(min,Math.min(max,paneEl.getBoundingClientRect().width+(e.key==="ArrowRight"?20:-20)));
      applyLayout();saveLayout();
    };
    handle.onpointerdown = e => {
      if (window.innerWidth <= 790 || e.button !== 0) return;
      e.preventDefault(); handle.setPointerCapture(e.pointerId);
      const startX = e.clientX, startW = paneEl.getBoundingClientRect().width;
      document.body.classList.add("resizing-col");
      const move = ev => {
        const w = Math.max(min, Math.min(max, Math.round(startW + ev.clientX - startX)));
        layout[prop] = w; applyLayout();
      };
      const up = () => {
        document.body.classList.remove("resizing-col");
        handle.removeEventListener("pointermove", move); handle.removeEventListener("pointerup", up);
        saveLayout();
      };
      handle.addEventListener("pointermove", move); handle.addEventListener("pointerup", up);
    };
  }
  const explorerPane = mainWs.querySelector(".explorer"), feedPaneEl = mainWs.querySelector(".feed");
  if (explorerPane) installSplitter(explorerPane, "explorer", 170, 460);
  if (feedPaneEl) installSplitter(feedPaneEl, "feed", 250, 680);
  if (qaControls) installSplitter(qaControls, "qa", 210, 480);

  // Horizontal drag splitter + collapsible headers for Task Tree & AI Sessions inside Explorer
  if (explorerContent && tasksSection && sessionsSection) {
    tasksSection.classList.add("explorer-tasks-sec");
    sessionsSection.classList.add("explorer-sessions-sec");
    const hSplit = node("div", "explorer-h-splitter");
    hSplit.setAttribute("role", "separator"); hSplit.setAttribute("aria-orientation", "horizontal");
    hSplit.title = label("Drag to resize Task Tree & AI Sessions · Double-click to reset", "드래그해 작업 트리·AI 세션 높이 조절 · 더블클릭해 초기화");
    tasksSection.after(hSplit);
    hSplit.ondblclick = () => { delete layout.tasksH; applyLayout(); saveLayout(); };
    hSplit.onpointerdown = e => {
      if (e.button !== 0) return;
      e.preventDefault(); hSplit.setPointerCapture(e.pointerId);
      tasksSection.classList.remove("sec-collapsed");
      const startY = e.clientY, startH = tasksSection.getBoundingClientRect().height;
      const maxH = Math.max(140, Math.round(explorerContent.getBoundingClientRect().height - 140));
      document.body.classList.add("resizing-row");
      const move = ev => {
        const h = Math.max(64, Math.min(maxH, Math.round(startH + (ev.clientY - startY))));
        layout.tasksH = h; applyLayout();
      };
      const up = () => {
        document.body.classList.remove("resizing-row");
        hSplit.removeEventListener("pointermove", move); hSplit.removeEventListener("pointerup", up);
        saveLayout();
      };
      hSplit.addEventListener("pointermove", move); hSplit.addEventListener("pointerup", up);
    };
    const installSectionFold = (sec, storeKey) => {
      const h3 = sec.querySelector("h3");
      if (!h3) return;
      const chev = node("button", "sec-fold-btn", "▾");
      chev.type = "button";
      const saved = (() => { try { return localStorage.getItem(storeKey) === "1"; } catch { return false; } })();
      const sync = folded => {
        sec.classList.toggle("sec-collapsed", folded);
        chev.textContent = folded ? "▸" : "▾";
        chev.setAttribute("aria-expanded", String(!folded));
        chev.title = folded ? label("Expand section", "섹션 펼치기") : label("Collapse section", "섹션 접기");
      };
      sync(saved);
      chev.onclick = () => {
        const next = !sec.classList.contains("sec-collapsed");
        sync(next);
        try { localStorage.setItem(storeKey, next ? "1" : "0"); } catch {}
      };
      h3.prepend(chev);
    };
    installSectionFold(tasksSection, "memdex.studio.foldTasks");
    installSectionFold(sessionsSection, "memdex.studio.foldSessions");
  }
  // Install vertical splitter on IDE chat-index when chats.js mounts it
  setTimeout(() => {
    const ideIndex = mainWs.querySelector(".chat-library .chat-index");
    if (ideIndex && !ideIndex.querySelector(".pane-splitter")) installSplitter(ideIndex, "ideList", 200, 520);
  }, 0);

  termResize.ondblclick = () => { delete layout.termH; applyLayout(); saveLayout(); if (attached && fit) api.resizeTerminal(...dimensions()).catch(error); };
  termResize.onpointerdown = e => {
    if (e.button !== 0) return;
    e.preventDefault(); termResize.setPointerCapture(e.pointerId);
    const startY = e.clientY, startH = panel.getBoundingClientRect().height;
    document.body.classList.add("resizing-row");
    const move = ev => {
      const h = Math.max(120, Math.min(Math.round(window.innerHeight * 0.65), Math.round(startH - (ev.clientY - startY))));
      layout.termH = h; applyLayout();
    };
    const up = () => {
      document.body.classList.remove("resizing-row");
      termResize.removeEventListener("pointermove", move); termResize.removeEventListener("pointerup", up);
      saveLayout(); if (attached && fit) api.resizeTerminal(...dimensions()).catch(error);
    };
    termResize.addEventListener("pointermove", move); termResize.addEventListener("pointerup", up);
  };
  applyLayout();

  // Singleton IDE Context Menu + Draggable/Resizable Detail Dialogs
  const ctxMenu = node("div", "ide-ctx-menu");
  ctxMenu.setAttribute("role", "menu"); ctxMenu.hidden = true;
  document.body.append(ctxMenu);
  let ctxReturnFocus = null;
  function closeContextMenu(restoreFocus = false) {
    if (ctxMenu.hidden) return;
    ctxMenu.hidden = true; ctxMenu.replaceChildren();
    if (restoreFocus && ctxReturnFocus?.isConnected) ctxReturnFocus.focus({ preventScroll: true });
    ctxReturnFocus = null;
  }
  function openContextMenu(x, y, items) {
    const clean = (items || []).filter(Boolean);
    while (clean.length && clean[0].type === "sep") clean.shift();
    while (clean.length && clean.at(-1).type === "sep") clean.pop();
    if (!clean.length) return;
    ctxReturnFocus = document.activeElement;
    ctxMenu.replaceChildren(...clean.map(item => {
      if (item.type === "sep") { const hr = node("div", "ide-ctx-sep"); hr.setAttribute("role", "separator"); return hr; }
      const b = node("button", "ide-ctx-item" + (item.danger ? " danger" : ""));
      b.type = "button"; b.setAttribute("role", "menuitem"); b.disabled = Boolean(item.disabled);
      b.append(node("span", "ide-ctx-label", item.label), item.hint ? node("kbd", "ide-ctx-hint", item.hint) : "");
      b.onclick = () => { closeContextMenu(false); item.run?.(); };
      return b;
    }));
    ctxMenu.hidden = false;
    ctxMenu.style.left = "0px"; ctxMenu.style.top = "0px";
    const rect = ctxMenu.getBoundingClientRect();
    const left = Math.max(8, Math.min(x, window.innerWidth - rect.width - 8));
    const top = Math.max(8, Math.min(y, window.innerHeight - rect.height - 8));
    ctxMenu.style.left = left + "px"; ctxMenu.style.top = top + "px";
    ctxMenu.querySelector("button:not(:disabled)")?.focus({ preventScroll: true });
  }
  ctxMenu.addEventListener("keydown", e => {
    const btns = [...ctxMenu.querySelectorAll("button:not(:disabled)")];
    if (!btns.length) return;
    const idx = btns.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); closeContextMenu(true); }
    else if (e.key === "ArrowDown") { e.preventDefault(); btns[(idx + 1) % btns.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); btns[(idx - 1 + btns.length) % btns.length].focus(); }
    else if (e.key === "Home") { e.preventDefault(); btns[0].focus(); }
    else if (e.key === "End") { e.preventDefault(); btns.at(-1).focus(); }
  });
  document.addEventListener("pointerdown", e => { if (!ctxMenu.hidden && !ctxMenu.contains(e.target)) closeContextMenu(false); }, true);
  window.addEventListener("blur", () => closeContextMenu(false));
  window.addEventListener("resize", () => closeContextMenu(false));

  function makeDialogInteractive(dlg, handleEl) {
    if (!dlg || dlg.dataset.ideInteractive) return;
    dlg.dataset.ideInteractive = "1";
    dlg.classList.add("ide-dialog-resizable");
    const grip = node("div", "dialog-resize-grip");
    grip.title = label("Drag corner to resize", "모서리를 드래그해 창 크기 조절");
    dlg.append(grip);
    const resetPos = () => {
      dlg.style.removeProperty("position"); dlg.style.removeProperty("margin");
      dlg.style.removeProperty("left"); dlg.style.removeProperty("top");
      dlg.style.removeProperty("width"); dlg.style.removeProperty("height");
      dlg.style.removeProperty("max-width"); dlg.style.removeProperty("max-height");
    };
    const header = handleEl || dlg.querySelector("h2");
    if (header) {
      header.classList.add("dialog-drag-handle");
      header.title = label("Drag to move · Double-click to reset size & position", "드래그해 이동 · 더블클릭해 위치·크기 초기화");
      header.ondblclick = resetPos;
      header.onpointerdown = e => {
        if (e.button !== 0 || e.target.closest("button,input,select")) return;
        e.preventDefault(); header.setPointerCapture(e.pointerId);
        const r = dlg.getBoundingClientRect();
        dlg.style.position = "fixed"; dlg.style.margin = "0";
        dlg.style.left = r.left + "px"; dlg.style.top = r.top + "px";
        dlg.style.width = r.width + "px";
        const dx = e.clientX - r.left, dy = e.clientY - r.top;
        const move = ev => {
          const nx = Math.max(8, Math.min(window.innerWidth - 120, Math.round(ev.clientX - dx)));
          const ny = Math.max(8, Math.min(window.innerHeight - 60, Math.round(ev.clientY - dy)));
          dlg.style.left = nx + "px"; dlg.style.top = ny + "px";
        };
        const up = () => { header.removeEventListener("pointermove", move); header.removeEventListener("pointerup", up); };
        header.addEventListener("pointermove", move); header.addEventListener("pointerup", up);
      };
    }
    grip.onpointerdown = e => {
      if (e.button !== 0) return;
      e.preventDefault(); grip.setPointerCapture(e.pointerId);
      const r = dlg.getBoundingClientRect();
      dlg.style.position = "fixed"; dlg.style.margin = "0";
      dlg.style.left = r.left + "px"; dlg.style.top = r.top + "px";
      dlg.style.maxWidth = "calc(100vw - 16px)"; dlg.style.maxHeight = "calc(100vh - 16px)";
      const startX = e.clientX, startY = e.clientY, startW = r.width, startH = r.height;
      const move = ev => {
        const w = Math.max(320, Math.min(window.innerWidth - r.left - 8, Math.round(startW + ev.clientX - startX)));
        const h = Math.max(220, Math.min(window.innerHeight - r.top - 8, Math.round(startH + ev.clientY - startY)));
        dlg.style.width = w + "px"; dlg.style.height = h + "px";
      };
      const up = () => { grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", up); };
      grip.addEventListener("pointermove", move); grip.addEventListener("pointerup", up);
    };
  }
  // IDE Notification Center, Stacked Interactive Toasts, Live AI Activity Indicator & Unread Badges
  const activityPill = node("button", "studio-activity-pill");
  activityPill.type = "button"; activityPill.hidden = true;
  const bellBtn = node("button", "studio-bell-btn");
  bellBtn.type = "button"; bellBtn.setAttribute("aria-haspopup", "dialog"); bellBtn.setAttribute("aria-expanded", "false");
  const bellIcon = node("span", "bell-icon", "🔔");
  const bellBadge = node("span", "bell-badge"); bellBadge.hidden = true;
  bellBtn.append(bellIcon, bellBadge);
  document.querySelector(".appbar .tools")?.prepend(activityPill, bellBtn);

  const notifPanel = node("section", "notif-panel");
  notifPanel.hidden = true; notifPanel.setAttribute("role", "dialog");
  const notifHead = node("header", "notif-head"), notifTitle = node("strong"), notifHeadActs = node("div", "notif-head-acts");
  const notifMarkAll = node("button", "notif-link"), notifClear = node("button", "notif-link");
  notifMarkAll.type = notifClear.type = "button";
  notifHeadActs.append(notifMarkAll, notifClear); notifHead.append(notifTitle, notifHeadActs);
  const notifList = node("div", "notif-list scroll");
  notifPanel.append(notifHead, notifList); document.body.append(notifPanel);

  const toastStack = node("div", "studio-toast-stack");
  toastStack.setAttribute("aria-live", "polite");
  document.body.append(toastStack);

  const notifications = [];
  const unreadChatRoots = new Set();
  let unreadNotifCount = 0, notifSeq = 0, runningChatId = null;

  window.studioUnreadChats = () => unreadChatRoots.size;
  let unreadShown = 0;
  function syncBadges() {
    if (unreadShown !== unreadChatRoots.size) {
      unreadShown = unreadChatRoots.size;
      document.dispatchEvent(new Event("studio-unread-change"));
    }
    const totalBadge = unreadNotifCount;
    bellBadge.textContent = totalBadge > 99 ? "99+" : String(totalBadge);
    bellBadge.hidden = totalBadge === 0;
    bellBtn.classList.toggle("has-unread", totalBadge > 0);
    const msgTab = el("view-messages");
    if (msgTab) {
      let tabDot = msgTab.querySelector(".tab-unread-badge");
      const showTabBadge = unreadChatRoots.size > 0 && el("qa-workspace") && !el("qa-workspace").hidden;
      if (showTabBadge) {
        if (!tabDot) { tabDot = node("span", "tab-unread-badge"); msgTab.append(tabDot); }
        tabDot.textContent = String(unreadChatRoots.size);
      } else if (tabDot) {
        tabDot.remove();
      }
    }
    api.setBadge?.(totalBadge).catch(() => {});
  }
  window.studioChatUnread = rootId => unreadChatRoots.has(String(rootId));

  function relTime(ts) {
    const sec = Math.max(0, Math.round((Date.now() - ts) / 1000));
    if (sec < 10) return label("just now", "방금 전");
    if (sec < 60) return sec + label("s ago", "초 전");
    const min = Math.floor(sec / 60);
    if (min < 60) return min + label("m ago", "분 전");
    return Math.floor(min / 60) + label("h ago", "시간 전");
  }
  function renderNotifPanel() {
    notifTitle.textContent = label("Notifications", "알림 센터") + (notifications.length ? " (" + notifications.length + ")" : "");
    notifMarkAll.textContent = label("Mark all read", "모두 읽음");
    notifClear.textContent = label("Clear", "비우기");
    notifMarkAll.hidden = unreadNotifCount === 0;
    notifClear.hidden = notifications.length === 0;
    if (!notifications.length) {
      notifList.replaceChildren(node("p", "empty", label("No notifications yet.", "아직 도착한 알림이 없어요.")));
      return;
    }
    notifList.replaceChildren(...notifications.map(item => {
      const card = node("div", "notif-item" + (item.unread ? " unread" : ""));
      card.dataset.level = item.level;
      const topRow = node("div", "notif-item-top");
      topRow.append(node("span", "notif-dot"), node("strong", "notif-item-title", item.title), node("time", "notif-time", relTime(item.ts)));
      card.append(topRow);
      if (item.body) card.append(node("p", "notif-item-body", item.body));
      if (item.onAction) {
        const act = node("button", "notif-action", item.actionLabel || label("Open", "열기"));
        act.type = "button";
        act.onclick = () => {
          item.unread = false;
          unreadNotifCount = notifications.filter(x => x.unread).length;
          syncBadges(); notifPanel.hidden = true; bellBtn.setAttribute("aria-expanded", "false");
          item.onAction();
        };
        card.append(act);
      }
      return card;
    }));
  }
  function pushNotification({ level = "info", title = "", body = "", actionLabel = "", onAction = null, desktop = false, silent = false, unread = !silent } = {}) {
    const cleanTitle = String(title || body || "").trim();
    const cleanBody = title ? String(body || "").trim() : "";
    if (!cleanTitle) return;
    const entry = { id: ++notifSeq, level, title: cleanTitle, body: cleanBody, actionLabel, onAction, ts: Date.now(), unread: Boolean(!silent && unread) };
    if (!silent) {
      notifications.unshift(entry);
      if (notifications.length > 40) notifications.length = 40;
      unreadNotifCount = notifications.filter(x => x.unread).length;
      syncBadges();
      if (!notifPanel.hidden) renderNotifPanel();
    }
    if (desktop) api.notify?.({ title: cleanTitle, body: cleanBody || cleanTitle }).catch(() => {});

    // Render stacked interactive toast card
    const card = node("div", "studio-toast-card");
    card.dataset.level = level; card.setAttribute("role", level === "error" ? "alert" : "status");
    const main = node("div", "toast-main");
    main.append(node("span", "notif-dot"), node("div", "toast-text"));
    main.lastChild.append(node("strong", "toast-title", cleanTitle));
    if (cleanBody) main.lastChild.append(node("span", "toast-body", cleanBody));
    const closeBtn = node("button", "toast-close", "×");
    closeBtn.type = "button"; closeBtn.setAttribute("aria-label", label("Dismiss", "닫기"));
    let timerId = null;
    const dismiss = () => { clearTimeout(timerId); card.remove(); };
    closeBtn.onclick = dismiss;
    card.append(main);
    if (onAction) {
      const actBtn = node("button", "toast-act", actionLabel || label("View", "보기"));
      actBtn.type = "button";
      actBtn.onclick = () => { dismiss(); onAction(); };
      card.append(actBtn);
    }
    card.append(closeBtn);
    toastStack.append(card);
    while (toastStack.children.length > 4) toastStack.firstElementChild?.remove();
    const ttl = level === "error" || level === "warn" ? 6000 : 3400;
    const arm = () => { clearTimeout(timerId); timerId = setTimeout(dismiss, ttl); };
    card.onmouseenter = () => clearTimeout(timerId);
    card.onmouseleave = arm;
    arm();
  }
  function showToast(msg, opts = {}) {
    const txt = String(msg || "").trim();
    if (!txt) return;
    const level = opts.level || (/실패|오류|못했|error|failed/i.test(txt) ? "error" : /✓|완료|저장|복사|생성|묶|분리|복원|초기화/.test(txt) ? "success" : "info");
    pushNotification({ level, title: txt, silent: opts.silent !== false, ...opts });
  }
  bellBtn.onclick = e => {
    e.stopPropagation();
    const opening = notifPanel.hidden;
    notifPanel.hidden = !opening;
    bellBtn.setAttribute("aria-expanded", String(opening));
    if (opening) {
      for (const n of notifications) n.unread = false;
      unreadNotifCount = 0; syncBadges(); renderNotifPanel();
    }
  };
  notifMarkAll.onclick = () => { for (const n of notifications) n.unread = false; unreadNotifCount = 0; syncBadges(); renderNotifPanel(); };
  notifClear.onclick = () => { notifications.length = 0; unreadNotifCount = 0; syncBadges(); renderNotifPanel(); };
  document.addEventListener("pointerdown", e => {
    if (!notifPanel.hidden && !notifPanel.contains(e.target) && !bellBtn.contains(e.target)) {
      notifPanel.hidden = true; bellBtn.setAttribute("aria-expanded", "false");
    }
  }, true);

  // Watch live Memdex state transitions for AI completion, failures, pending runs & unread replies
  let watchedInit = false, watchedMaxId = 0;
  const watchedStates = new Map();
  function openMessageById(mid) {
    ensureConversationsView();
    const targetMsg = history.get(mid) || data.messages.find(x => x.id === mid);
    if (targetMsg) {
      const rootKey = String(targetMsg.chatRoot || targetMsg.id);
      unreadChatRoots.delete(rootKey);
      studioNewChat = false; choose(targetMsg.id); pane("reader"); render();
      document.dispatchEvent(new CustomEvent("studio-open-chat", { detail: targetMsg }));
      syncBadges();
    }
  }
  function watchIdeNotifications() {
    const msgs = data.messages || [];
    let runningCount = 0;
    runningChatId = null;
    for (const m of msgs) {
      const statuses = [
        ...(m.auto ? [[m.to, m.auto]] : []),
        ...(m.collaboration ? [[m.to, m.collaboration]] : []),
        ...Object.entries(m.modelStatuses || {}),
      ];
      for (const [modelKey, st] of statuses) {
        if (!st) continue;
        if (st.state === "queued" || st.state === "running") {
          runningCount++;
          if (!runningChatId) runningChatId = m.id;
        }
        const sigKey = m.id + "|" + modelKey;
        const prev = watchedStates.get(sigKey);
        watchedStates.set(sigKey, st.state);
        if (watchedInit && prev && prev !== st.state && ["failed", "interrupted", "truncated"].includes(st.state)) {
          const who = agent(modelKey);
          const isWarn = st.state === "truncated";
          pushNotification({
            level: isWarn ? "warn" : "error",
            title: isWarn ? label(who + " hit length limit", who + " 응답 길이 한도 도달") : label(who + " reply failed", who + " 응답 실패"),
            body: (st.error || m.subject || m.body || "").slice(0, 120),
            actionLabel: label("Inspect", "확인"),
            onAction: () => openMessageById(m.id),
            desktop: true,
          });
        }
      }
      if (watchedInit && m.id > watchedMaxId) {
        const isHuman = session(m.from)?.agent === "studio-user";
        if (!isHuman && (!m.collaborationStep || ["synthesis","revision"].includes(m.collaborationStep.stage))) {
          const rootId = String(m.chatRoot || m.id);
          const curRoot = thread[0] ? String(thread[0].chatRoot || thread[0].id) : "";
          const qaOpen = el("qa-workspace") && !el("qa-workspace").hidden;
          const isAway = rootId !== curRoot || qaOpen || !document.hasFocus();
          if (isAway) {
            unreadChatRoots.add(rootId);
          }
          const who = agent(m.from);
          const hasDiff = Boolean(m.fileEdit && !m.fileEdit.applied);
          if(isAway || hasDiff)pushNotification({
            level: "success",
            title: hasDiff ? label(who + " proposed file edits", who + " 파일 변경 제안 도착") : label(who + " replied", who + " 응답 도착"),
            body: (m.body || "").replace(/\s+/g, " ").slice(0, 110),
            actionLabel: label("Open chat", "대화 보기"),
            onAction: () => openMessageById(m.id),
            unread: isAway,
            desktop: isAway,
          });
        }
      }
    }
    if (msgs.length) watchedMaxId = Math.max(watchedMaxId, ...msgs.map(m => m.id));
    watchedInit = true;
    activityPill.hidden = runningCount === 0;
    if (runningCount > 0) {
      activityPill.replaceChildren(node("span", "activity-dot"),
        node("span", "", label("AI working · " + runningCount, "AI 응답 생성 중 · " + runningCount)));
      activityPill.title = label("Click to jump to the active AI conversation", "클릭해 응답 생성 중인 대화로 이동");
    }
    syncBadges();
  }
  activityPill.onclick = () => { if (runningChatId) openMessageById(runningChatId); };
  document.addEventListener("studio-open-chat", e => {
    const m = e.detail;
    if (m && unreadChatRoots.delete(String(m.chatRoot || m.id))) {
      syncBadges();
      feed();
    }
  });
  el("view-messages")?.addEventListener("click", () => syncBadges());
  document.addEventListener("memdex-state", watchIdeNotifications);

  const fbEl = el("feedback");
  if (fbEl) {
    new MutationObserver(() => { if (fbEl.textContent) showToast(fbEl.textContent, { silent: true }); })
      .observe(fbEl, { childList: true, characterData: true, subtree: true });
  }
  const copyClip = text => {
    if (!text) return;
    navigator.clipboard?.writeText(String(text)).then(() => {
      el("feedback").textContent = label("Copied to clipboard.", "클립보드에 복사했어요.");
      showToast(label("Copied to clipboard ✓", "클립보드에 복사됨 ✓"), { level: "success", silent: true });
    }).catch(() => {});
  };
  window.studioIDE = { openContextMenu, closeContextMenu, makeDialogInteractive, copy: copyClip, toast: showToast, notify: pushNotification };

  // Global IDE Right-Click Context Menus (Reader messages, Code blocks, Feed chats, Explorer tasks/sessions, Project picker)
  document.addEventListener("contextmenu", e => {
    if (e.target.closest(".xterm")) return;
    const entry = e.target.closest("#reader article.entry");
    if (entry) {
      e.preventDefault();
      const mid = Number(entry.id.replace("entry-", ""));
      const m = thread.find(item => item.id === mid);
      const codePre = e.target.closest(".code-card")?.querySelector("pre.code-pre");
      const retryBtn = entry.querySelector(".model-status button.qa-button");
      const items = [];
      if (codePre) items.push({ label: label("Copy code block", "코드 블록 복사"), run: () => copyClip(codePre.textContent) });
      if (m) {
        items.push({ label: label("Copy message text", "메시지 원문 복사"), run: () => copyClip(m.body) });
        items.push({ label: label("Quote in composer", "입력창에 인용"), run: () => document.dispatchEvent(new CustomEvent("studio-cmd-quote", { detail: m.body })) });
        items.push({ label: label("Continue chat from here", "이 메시지에서 이어쓰기"), run: () => document.dispatchEvent(new CustomEvent("studio-open-chat", { detail: m })) });
        if (retryBtn && !retryBtn.disabled) items.push({ label: label("Retry failed model", "실패한 모델 재시도"), run: () => retryBtn.click() });
        items.push({ type: "sep" }, { label: label("Copy message ID", "메시지 #ID 복사"), hint: "#" + m.id, run: () => copyClip("#" + m.id) });
      }
      openContextMenu(e.clientX, e.clientY, items);
      return;
    }
    const feedRow = e.target.closest("#messages button.message");
    if (feedRow) {
      e.preventDefault();
      const subj = feedRow.querySelector(".chat-subject")?.textContent || feedRow.querySelector(".preview")?.textContent || "";
      const key = (feedRow.dataset.key || "").replace("msg-", "");
      const rootId = feedRow.dataset.chatRoot || key;
      const cf = loadChatFolders();
      const isStar = cf.starred.includes(rootId);
      const curFolder = cf.assign[rootId] || "";
      const folderItems = cf.folders.map(f => ({
        label: (curFolder === f.id ? "✓ " : "📁 ") + f.name,
        run: () => assignChatToFolder(rootId, curFolder === f.id ? "" : f.id),
      }));
      openContextMenu(e.clientX, e.clientY, [
        { label: label("Open conversation", "대화 열기"), run: () => feedRow.click() },
        rootId ? { label: isStar ? label("Remove ★ Star", "★ 중요 해제") : label("Mark ★ Important", "★ 중요 대화로 표시"), run: () => toggleStarChat(rootId) } : null,
        { type: "sep" },
        ...folderItems,
        rootId ? { label: label("+ Put in new folder…", "+ 새 대화 폴더에 넣기…"), run: () => openSettingsModal("chats", { assignChatRoot: rootId }) } : null,
        curFolder ? { label: label("Remove from folder", "폴더에서 빼기"), run: () => assignChatToFolder(rootId, "") } : null,
        { type: "sep" },
        subj ? { label: label("Copy subject", "대화 제목 복사"), run: () => copyClip(subj) } : null,
        key ? { label: label("Copy chat ID", "대화 #ID 복사"), hint: "#" + key, run: () => copyClip("#" + key) } : null,
      ]);
      return;
    }
    const taskBtn = e.target.closest('#tasks button.nav-row[data-key^="task-"]');
    if (taskBtn) {
      e.preventDefault();
      const tid = Number(taskBtn.dataset.key.slice(5));
      const task = data.tasks.find(x => x.id === tid);
      openContextMenu(e.clientX, e.clientY, [
        { label: label("Filter messages for task", "이 작업 메시지 보기"), run: () => taskBtn.click() },
        { label: label("Open in Review Studio (QA)", "QA 리뷰 스튜디오에서 열기"), run: () => { el("view-qa").click(); setTimeout(() => document.querySelector('#qa-task [data-task="' + tid + '"]')?.click(), 60); } },
        { type: "sep" },
        { label: label("Copy task ID & title", "작업 #ID·제목 복사"), hint: "#" + tid, run: () => copyClip("#" + tid + " " + (task?.title || "")) },
      ]);
      return;
    }
    const sessBtn = e.target.closest('#sessions button.nav-row[data-key^="chat-"]');
    if (sessBtn) {
      e.preventDefault();
      const sid = sessBtn.dataset.key.slice(5);
      openContextMenu(e.clientX, e.clientY, [
        { label: label("Filter messages for session", "이 세션 메시지 보기"), run: () => sessBtn.click() },
        { label: label("Copy session identity", "세션 주소 복사"), run: () => copyClip(sid) },
      ]);
      return;
    }
    if (e.target.closest("#studio-project-picker")) {
      e.preventDefault();
      openContextMenu(e.clientX, e.clientY, [
        { label: label("Switch project…", "프로젝트 전환…"), hint: "Ctrl+Shift+O", run: () => projectButton.click() },
        { label: label("Create new project…", "새 프로젝트 만들기…"), hint: "Ctrl+Shift+N", run: openNewProjectModal },
        { label: label("Open local folder…", "로컬 폴더 열기…"), run: () => folder.click() },
        { type: "sep" },
        current?.folder ? { label: label("Reveal in Explorer", "탐색기에서 폴더 열기"), run: () => api.revealFolder().catch(error) } : null,
        current?.folder ? { label: label("Copy folder path", "폴더 경로 복사"), run: () => copyClip(current.folder) } : null,
      ]);
    }
  });

  // New Project Creation Wizard (Ctrl+Shift+N)
  const newProjDlg = node("dialog", "model-dialog new-project-dialog");
  const npForm = node("form"), npHead = node("div", "tab-heading"), npTitle = node("h2"), npClose = node("button", "qa-button");
  npClose.type = "button"; npHead.append(npTitle, npClose);
  const npFields = node("fieldset");
  const npNameRow = node("label"), npNameCap = node("span"), npName = node("input");
  npName.id = "new-proj-name"; npName.maxLength = 64; npName.required = true; npName.autocomplete = "off";
  npNameRow.htmlFor = npName.id; npNameRow.append(npNameCap, npName);
  const npParentRow = node("div", "np-parent-block"), npParentCap = node("label"), npParentLine = node("div", "np-parent-row");
  const npParent = node("input"), npBrowse = node("button", "qa-button");
  npParent.id = "new-proj-parent"; npParent.required = true; npParentCap.htmlFor = npParent.id;
  npBrowse.type = "button"; npParentLine.append(npParent, npBrowse);
  const npPreview = node("p", "np-preview");
  npParentRow.append(npParentCap, npParentLine, npPreview);
  const npTplLabel = node("span", "np-section-label"), npTplGrid = node("div", "np-templates");
  const npChecks = node("div", "np-checks");
  const npGitLabel = node("label", "skills-check"), npGit = node("input"), npGitText = node("span");
  npGit.type = "checkbox"; npGit.checked = true; npGitLabel.append(npGit, npGitText);
  const npMemLabel = node("label", "skills-check"), npMem = node("input"), npMemText = node("span");
  npMem.type = "checkbox"; npMem.checked = true; npMemLabel.append(npMem, npMemText);
  npChecks.append(npGitLabel, npMemLabel);
  const npErr = node("p", "compose-error"); npErr.setAttribute("role", "alert");
  const npActions = node("div", "model-actions"), npCancel = node("button", "qa-button"), npSubmit = node("button", "qa-primary");
  npCancel.type = "button"; npSubmit.type = "submit"; npActions.append(npCancel, npSubmit);
  npFields.append(npNameRow, npParentRow, npTplLabel, npTplGrid, npChecks);
  npForm.append(npHead, npFields, npErr, npActions);
  newProjDlg.append(npForm); document.body.append(newProjDlg);
  makeDialogInteractive(newProjDlg, npHead);
  let npTemplate = "python", npBusy = false;
  function npTemplates() {
    return [
      { id: "empty", title: label("Empty", "빈 프로젝트"), desc: label("README.md · .gitignore", "README.md · .gitignore") },
      { id: "python", title: "Python", desc: label("pyproject.toml · src/ · tests/", "pyproject.toml · src/ · tests/") },
      { id: "web", title: label("Web App", "웹 앱"), desc: label("HTML · CSS · JS · package.json", "HTML · CSS · JS · package.json") },
      { id: "node", title: "Node.js", desc: label("package.json · index.js (ESM)", "package.json · index.js (ESM)") },
      { id: "skill", title: label("Agent Skill", "AI 스킬"), desc: label("SKILL.md · references/", "SKILL.md · references/") },
    ];
  }
  function updateNpPreview() {
    const p = npParent.value.trim().replace(/[\\/]+$/, "");
    const n = npName.value.trim() || "my-project";
    const sep = p.includes("\\") ? "\\" : "/";
    npPreview.textContent = p ? label("Creates: ", "생성 경로: ") + p + sep + n : "";
  }
  function renderNpTemplates() {
    npTplGrid.replaceChildren(...npTemplates().map(t => {
      const b = node("button", "np-tpl-card"); b.type = "button";
      b.setAttribute("aria-pressed", String(npTemplate === t.id));
      b.append(node("strong", "", t.title), node("small", "", t.desc));
      b.onclick = () => { npTemplate = t.id; renderNpTemplates(); };
      return b;
    }));
  }
  function openNewProjectModal() {
    closeContextMenu(false);
    closeOtherModals(newProjDlg);
    npTitle.textContent = label("Create new project", "새 프로젝트 만들기");
    npClose.textContent = label("Close", "닫기");
    npNameCap.textContent = label("Project name", "프로젝트 이름");
    npName.placeholder = label("e.g. my-ai-app", "예: my-ai-app");
    npParentCap.textContent = label("Location (parent folder)", "저장 위치 (상위 폴더)");
    npBrowse.textContent = label("Browse…", "찾아보기…");
    npTplLabel.textContent = label("Starter template", "시작 템플릿");
    npGitText.textContent = label("Initialize Git repository (git init)", "Git 저장소 초기화 (git init)");
    npMemText.textContent = label("Index & register in Memdex", "Memdex 프로젝트 자동 초기화");
    npCancel.textContent = label("Cancel", "취소");
    npSubmit.textContent = label("Create & Open", "만들고 열기");
    npName.value = ""; npErr.textContent = "";
    if (!npParent.value.trim()) npParent.value = defaultParent || "";
    renderNpTemplates(); updateNpPreview();
    if (!newProjDlg.open) newProjDlg.showModal(); npName.focus();
  }
  newProjectBtn.onclick = openNewProjectModal;
  newProjectDrawerBtn.onclick = () => { drawer.close(); openNewProjectModal(); };
  npClose.onclick = npCancel.onclick = () => newProjDlg.close();
  npName.oninput = npParent.oninput = updateNpPreview;
  npBrowse.onclick = async () => {
    try {
      const picked = await api.pickParentFolder(npParent.value.trim() || defaultParent);
      if (picked) { npParent.value = picked; updateNpPreview(); }
    } catch (err) { npErr.textContent = err.message || String(err); }
  };
  newProjDlg.addEventListener("click", e => {
    if (e.target === newProjDlg && !npBusy) {
      const r = newProjDlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) newProjDlg.close();
    }
  });
  npForm.onsubmit = async e => {
    e.preventDefault();
    if (npBusy) return;
    npBusy = true; npFields.disabled = true; npSubmit.disabled = npCancel.disabled = npClose.disabled = true; npErr.textContent = "";
    npSubmit.textContent = label("Creating…", "생성 중…");
    try {
      await api.createProject({
        name: npName.value.trim(),
        parent: npParent.value.trim(),
        template: npTemplate,
        initGit: npGit.checked,
        initMemdex: npMem.checked,
      });
      newProjDlg.close();
    } catch (err) {
      npErr.textContent = String(err.message || err).replace(/^Error invoking remote method 'studio':\s*(?:Error:\s*)?/, "");
      npSubmit.textContent = label("Create & Open", "만들고 열기");
    } finally {
      npBusy = false; npFields.disabled = false; npSubmit.disabled = npCancel.disabled = npClose.disabled = false;
    }
  };

  // Quick Task Creation inside Conversations Explorer Sidebar
  const quickTaskDlg = node("dialog", "model-dialog");
  const qtForm = node("form"), qtTitle = node("h2"), qtFields = node("fieldset");
  const qtNameRow = node("label"), qtNameCap = node("span"), qtName = node("input");
  qtName.id = "qt-title"; qtName.maxLength = 200; qtName.required = true; qtNameRow.htmlFor = qtName.id;
  qtNameRow.append(qtNameCap, qtName);
  const qtCritRow = node("label"), qtCritCap = node("span"), qtCrit = node("input");
  qtCrit.id = "qt-crit"; qtCrit.maxLength = 2000; qtCrit.required = true; qtCritRow.htmlFor = qtCrit.id;
  qtCritRow.append(qtCritCap, qtCrit);
  const qtErr = node("p", "compose-error"); qtErr.setAttribute("role", "alert");
  const qtActions = node("div", "model-actions"), qtCancel = node("button", "qa-button"), qtSave = node("button", "qa-primary");
  qtCancel.type = "button"; qtSave.type = "submit"; qtActions.append(qtCancel, qtSave);
  qtFields.append(qtNameRow, qtCritRow); qtForm.append(qtTitle, qtFields, qtErr, qtActions);
  quickTaskDlg.append(qtForm); document.body.append(quickTaskDlg);
  makeDialogInteractive(quickTaskDlg, qtTitle);
  let qtBusy = false;
  function openQuickTaskModal() {
    if (!current?.folder) {
      showToast(label("Open a local project folder to create tasks.", "작업을 만들려면 로컬 프로젝트 폴더를 열어 주세요."));
      return;
    }
    closeContextMenu(false); closeOtherModals(quickTaskDlg);
    qtTitle.textContent = label("Create project task", "새 프로젝트 작업 만들기");
    qtNameCap.textContent = label("Task title", "작업 이름");
    qtName.placeholder = label("e.g. Add OAuth login flow", "예: 로그인 흐름 구현");
    qtCritCap.textContent = label("Acceptance criterion", "완료 기준");
    qtCrit.placeholder = label("e.g. Tests pass and UI verified", "예: 단위 테스트 통과 및 UI 확인");
    qtCancel.textContent = label("Cancel", "취소"); qtSave.textContent = label("Create task", "작업 만들기");
    qtName.value = ""; qtCrit.value = ""; qtErr.textContent = "";
    if (!quickTaskDlg.open) quickTaskDlg.showModal(); qtName.focus();
  }
  qtCancel.onclick = () => quickTaskDlg.close();
  quickTaskDlg.addEventListener("click", e => {
    if (e.target === quickTaskDlg && !qtBusy) {
      const r = quickTaskDlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) quickTaskDlg.close();
    }
  });
  qtForm.onsubmit = async e => {
    e.preventDefault(); if (qtBusy) return;
    qtBusy = true; qtFields.disabled = true; qtSave.disabled = qtCancel.disabled = true; qtErr.textContent = "";
    try {
      const created = await api.write(api.token, "task", { title: qtName.value.trim(), criterion: qtCrit.value.trim() });
      quickTaskDlg.close();
      showToast(label("Task #" + created.id + " created ✓", "작업 #" + created.id + " 생성됨 ✓"));
      void refresh();
    } catch (err) {
      qtErr.textContent = String(err.message || err).replace(/^Error invoking remote method 'studio':\s*(?:Error:\s*)?/, "");
    } finally { qtBusy = false; qtFields.disabled = false; qtSave.disabled = qtCancel.disabled = false; }
  };
  const addTaskQuickBtn = node("button", "explorer-add-task", "+");
  addTaskQuickBtn.type = "button";
  addTaskQuickBtn.onclick = openQuickTaskModal;
  if (!new URL(location.href).searchParams.has("history")) {
    el("task-count")?.after(addTaskQuickBtn);
  }

  // Copy full conversation thread as Markdown in Reader pane header
  const copyThreadBtn = node("button", "reader-copy-thread");
  copyThreadBtn.type = "button";
  copyThreadBtn.onclick = () => {
    if (!thread.length) {
      showToast(label("No messages in this conversation yet.", "복사할 대화가 아직 없어요."));
      return;
    }
    const md = thread.map(m => "### " + agent(m.from) + " → " + agent(m.to) + " (#" + m.id + ")\n\n" + (m.body || "")).join("\n\n---\n\n");
    copyClip(md);
    showToast(label("Conversation copied as Markdown ✓", "전체 대화를 Markdown으로 복사됨 ✓"));
  };
  el("new-reply")?.before(copyThreadBtn);

  // Chat Folders & Drag-and-Drop Conversation Grouping
  let activeChatFolder = "all", draggedChatRoot = "";
  const chatFolderBar = node("div", "chat-folder-bar");
  document.querySelector(".feed-head")?.append(chatFolderBar);
  function chatFolderStorageKey() {
    return "memdex.studio.chatFolders.v1:" + (current?.key || data.projectKey || "default");
  }
  function loadChatFolders() {
    try {
      const raw = JSON.parse(localStorage.getItem(chatFolderStorageKey()) || "{}");
      return {
        folders: Array.isArray(raw.folders) ? raw.folders.filter(f => f?.id && f?.name) : [],
        starred: Array.isArray(raw.starred) ? raw.starred.map(String) : [],
        assign: raw.assign && typeof raw.assign === "object" ? raw.assign : {},
      };
    } catch { return { folders: [], starred: [], assign: {} }; }
  }
  function saveChatFolders(cf) {
    try { localStorage.setItem(chatFolderStorageKey(), JSON.stringify(cf)); } catch {}
    renderChatFolderBar();
    feed();
  }
  function toggleStarChat(rootId) {
    const cf = loadChatFolders(), id = String(rootId);
    const has = cf.starred.includes(id);
    cf.starred = has ? cf.starred.filter(x => x !== id) : [...cf.starred, id];
    saveChatFolders(cf);
    showToast(has ? label("Removed ★ star", "★ 중요 표시 해제") : label("Marked ★ important", "★ 중요 대화로 저장됨"));
  }
  function assignChatToFolder(rootId, folderId) {
    const cf = loadChatFolders(), id = String(rootId);
    if (folderId) cf.assign[id] = folderId;
    else delete cf.assign[id];
    saveChatFolders(cf);
    const fname = cf.folders.find(f => f.id === folderId)?.name;
    showToast(fname ? label("Moved chat to " + fname + " ✓", "대화를 '" + fname + "' 폴더로 묶었어요 ✓") : label("Removed from folder ✓", "폴더에서 분리됨 ✓"));
  }
  window.studioEmptyText = () => activeChatFolder === "unread" ? label("No unread chats.", "읽지 않은 대화가 없어요.") : "";
  window.studioChatFilter = rootId => {
    if (activeChatFolder === "all") return !window.studioChatAlert?.(rootId);
    if (activeChatFolder === "alerts") return Boolean(window.studioChatAlert?.(rootId));
    const cf = loadChatFolders(), id = String(rootId);
    if (activeChatFolder === "unread") return Boolean(window.studioChatUnread?.(id));
    if (activeChatFolder === "starred") return cf.starred.includes(id);
    return cf.assign[id] === activeChatFolder;
  };
  window.studioChatBadges = rootId => {
    const cf = loadChatFolders(), id = String(rootId), out = [];
    if (cf.starred.includes(id)) out.push("★");
    const fid = cf.assign[id];
    const f = fid && cf.folders.find(x => x.id === fid);
    if (f) out.push("📁 " + f.name);
    return out;
  };
  let chatAlertCount = 0;
  window.studioChatAlertCount = count => {
    if (count === chatAlertCount) return;
    chatAlertCount = count;
    if (!count && activeChatFolder === "alerts") activeChatFolder = "all";
    renderChatFolderBar();
  };
  function renderChatFolderBar() {
    const cf = loadChatFolders();
    const makePill = (id, text, count, dropFn, ctxFn) => {
      const b = node("button", "chat-folder-pill"); b.type = "button";
      b.setAttribute("aria-pressed", String(activeChatFolder === id));
      b.append(document.createTextNode(text), count ? node("span", "chat-folder-cnt", String(count)) : "");
      b.onclick = () => { activeChatFolder = id; renderChatFolderBar(); feed(); };
      if (dropFn) {
        b.ondragover = ev => { if (draggedChatRoot) { ev.preventDefault(); b.classList.add("drop-target"); } };
        b.ondragleave = () => b.classList.remove("drop-target");
        b.ondrop = ev => {
          b.classList.remove("drop-target");
          const rid = ev.dataTransfer?.getData("application/x-memdex-chat") || draggedChatRoot;
          draggedChatRoot = "";
          if (!rid) return;
          ev.preventDefault(); dropFn(rid);
        };
      }
      if (ctxFn) b.oncontextmenu = ctxFn;
      return b;
    };
    const pills = [
      makePill("all", label("All", "전체"), 0, rid => assignChatToFolder(rid, "")),
      makePill("unread", label("Unread", "읽지 않음"), window.studioUnreadChats?.() || 0),
      makePill("starred", "★ " + label("Starred", "중요"), cf.starred.length, rid => {
        const cur = loadChatFolders();
        if (!cur.starred.includes(String(rid))) toggleStarChat(rid);
      }),
      ...cf.folders.map(f => {
        const cnt = Object.values(cf.assign).filter(v => v === f.id).length;
        return makePill(f.id, "📁 " + f.name, cnt, rid => assignChatToFolder(rid, f.id), ev => {
          ev.preventDefault();
          openContextMenu(ev.clientX, ev.clientY, [
            { label: label("Manage folders…", "폴더 이름 변경·관리…"), run: () => openSettingsModal("chats") },
            { label: label("Delete folder", "폴더 삭제"), danger: true, run: () => {
              const cur = loadChatFolders();
              cur.folders = cur.folders.filter(x => x.id !== f.id);
              for (const [k, v] of Object.entries(cur.assign)) if (v === f.id) delete cur.assign[k];
              if (activeChatFolder === f.id) activeChatFolder = "all";
              saveChatFolders(cur);
            } },
          ]);
        });
      }),
    ];
    const addBtn = node("button", "chat-folder-pill chat-folder-add", label("+ Folder", "+ 폴더"));
    addBtn.type = "button";
    addBtn.title = label("Create a chat folder (or drop a chat here)", "새 대화 폴더 만들기 (대화를 여기로 드래그해도 돼요)");
    addBtn.onclick = () => openSettingsModal("chats");
    addBtn.ondragover = ev => { if (draggedChatRoot) { ev.preventDefault(); addBtn.classList.add("drop-target"); } };
    addBtn.ondragleave = () => addBtn.classList.remove("drop-target");
    addBtn.ondrop = ev => {
      addBtn.classList.remove("drop-target");
      const rid = ev.dataTransfer?.getData("application/x-memdex-chat") || draggedChatRoot;
      draggedChatRoot = "";
      if (!rid) return;
      ev.preventDefault(); openSettingsModal("chats", { assignChatRoot: rid });
    };
    if (chatAlertCount) pills.push(makePill("alerts", label("Alerts", "알림"), chatAlertCount));
    pills.push(addBtn);
    chatFolderBar.replaceChildren(...pills);
  }
  document.addEventListener("studio-unread-change", () => {
    renderChatFolderBar();
    if (activeChatFolder === "unread") feed();
  });
  el("messages").addEventListener("dragstart", ev => {
    const row = ev.target.closest?.("button.message[data-chat-root]");
    if (!row) return;
    draggedChatRoot = row.dataset.chatRoot;
    ev.dataTransfer?.setData("application/x-memdex-chat", draggedChatRoot);
    row.classList.add("dragging");
  });
  el("messages").addEventListener("dragend", ev => {
    draggedChatRoot = "";
    ev.target.closest?.("button.message")?.classList.remove("dragging");
    chatFolderBar.querySelectorAll(".drop-target").forEach(x => x.classList.remove("drop-target"));
  });
  renderChatFolderBar();

  // Studio Settings & Custom Group Manager Modal (Ctrl+,)
  const settingsDlg = node("dialog", "model-dialog settings-dialog");
  const stHead = node("div", "tab-heading"), stTitle = node("h2"), stClose = node("button", "qa-button");
  stClose.type = "button"; stHead.append(stTitle, stClose);
  const stTabs = node("div", "drawer-tabs settings-tabs"), stBody = node("div", "settings-body scroll");
  settingsDlg.append(stHead, stTabs, stBody); document.body.append(settingsDlg);
  makeDialogInteractive(settingsDlg, stHead);
  let stTab = "projects", stOpts = {}, stEditGroupId = "", stGroupMembers = new Set(), stGroupColor = "", stProjSearch = "";
  const colorChoices = [
    ["", label("Default", "기본")], ["blue", "Blue"], ["indigo", "Indigo"], ["amber", "Amber"],
    ["emerald", "Emerald"], ["rose", "Rose"], ["violet", "Violet"], ["cyan", "Cyan"],
  ];
  function openSettingsModal(tab = "projects", opts = {}) {
    closeContextMenu(false); closeOtherModals(settingsDlg);
    stTab = tab; stOpts = opts || {}; stProjSearch = "";
    if (opts.editGroupId) {
      stEditGroupId = opts.editGroupId;
      const cl = buildProjectClusters().find(c => c.id === opts.editGroupId);
      stGroupMembers = new Set(cl ? cl.members.map(m => m.key) : []);
      stGroupColor = cl?.color || "";
    } else if (opts.createSeed) {
      stEditGroupId = "";
      stGroupMembers = new Set(opts.createSeed);
      stGroupColor = "blue";
    } else {
      stEditGroupId = "";
      stGroupMembers = new Set();
      stGroupColor = "";
    }
    stTitle.textContent = label("Studio Settings & Group Manager", "스튜디오 설정 · 그룹 관리");
    stClose.textContent = label("Close", "닫기");
    renderSettingsBody();
    if (!settingsDlg.open) settingsDlg.showModal();
  }
  function renderSettingsBody() {
    stTabs.replaceChildren(...[
      ["projects", label("Project Groups", "프로젝트 묶음")],
      ["chats", label("Chat Folders", "대화 폴더")],
      ["prefs", label("Appearance & UX", "화면·편의")],
    ].map(([id, text]) => {
      const b = node("button", "drawer-tab"); b.type = "button"; b.textContent = text;
      b.setAttribute("aria-pressed", String(stTab === id));
      b.onclick = () => { stTab = id; renderSettingsBody(); };
      return b;
    }));
    if (stTab === "projects") {
      const clusters = buildProjectClusters();
      const customClusters = clusters.filter(c => c.manual);
      const wrap = node("div", "settings-pane");
      const tidy=node("button","qa-button",label("Organize projects…","프로젝트 정리…"));tidy.type="button";
      tidy.onclick=()=>{settingsDlg.close();document.dispatchEvent(new Event("studio-open-organize"));};
      wrap.append(tidy);
      // Editor form for creating or editing a custom project group
      const edBox = node("form", "settings-card");
      const editingCluster = stEditGroupId ? customClusters.find(c => c.id === stEditGroupId) : null;
      const edTitle = node("h3", "", editingCluster ? label("Edit group: ", "그룹 편집: ") + editingCluster.name : label("Create custom project group", "새 프로젝트 그룹 묶기"));
      const nameIn = node("input"); nameIn.maxLength = 64; nameIn.required = true;
      nameIn.placeholder = label("Group name (e.g. Game Projects, Work Tools…)", "그룹 이름 (예: 게임 모음, 업무 툴…)");
      nameIn.value = editingCluster ? editingCluster.name : (stGroupMembers.size ? (names.get([...stGroupMembers][0]) || "") + " " + label("Group", "묶음") : "");
      const colorBar = node("div", "color-swatch-bar");
      for (const [cid, clabel] of colorChoices) {
        const sw = node("button", "color-swatch"); sw.type = "button"; sw.dataset.color = cid || "none";
        sw.title = clabel; sw.setAttribute("aria-pressed", String(stGroupColor === cid));
        sw.onclick = () => { stGroupColor = cid; for (const el of colorBar.children) el.setAttribute("aria-pressed", String(el === sw)); };
        colorBar.append(sw);
      }
      const pFilter = node("input", "qa-search"); pFilter.type = "search"; pFilter.value = stProjSearch;
      pFilter.placeholder = label("Filter projects to include…", "묶을 프로젝트 검색…");
      const checkList = node("div", "settings-check-list scroll");
      function drawChecklist() {
        const q = pFilter.value.trim().toLocaleLowerCase();
        const rows = groups.filter(g => !q || (g.name + " " + g.key + " " + (g.cluster?.name || "")).toLocaleLowerCase().includes(q));
        checkList.replaceChildren(...rows.map(g => {
          const lbl = node("label", "settings-proj-check");
          const cb = node("input"); cb.type = "checkbox"; cb.checked = stGroupMembers.has(g.key);
          cb.onchange = () => { if (cb.checked) stGroupMembers.add(g.key); else stGroupMembers.delete(g.key); };
          const txt = node("span", "settings-proj-label");
          txt.append(node("strong", "", names.get(g.key) || g.name), node("small", "", g.key));
          lbl.append(cb, txt);
          return lbl;
        }));
      }
      pFilter.oninput = () => { stProjSearch = pFilter.value; drawChecklist(); };
      drawChecklist();
      const edBtns = node("div", "model-actions");
      if (editingCluster) {
        const cancelEd = node("button", "qa-button", label("Cancel edit", "편집 취소")); cancelEd.type = "button";
        cancelEd.onclick = () => { stEditGroupId = ""; stGroupMembers = new Set(); stGroupColor = ""; renderSettingsBody(); };
        edBtns.append(cancelEd);
      }
      const saveEd = node("button", "qa-primary", editingCluster ? label("Save group", "그룹 저장") : label("Create group", "묶음 만들기"));
      saveEd.type = "submit"; edBtns.append(saveEd);
      edBox.append(edTitle, nameIn, colorBar, pFilter, checkList, edBtns);
      edBox.onsubmit = async ev => {
        ev.preventDefault();
        const nm = nameIn.value.trim(), mems = [...stGroupMembers];
        if (!nm || !mems.length) { showToast(label("Enter a name and select at least 1 project.", "그룹 이름과 1개 이상의 프로젝트를 선택하세요.")); return; }
        if (editingCluster) {
          await runProjectPref({ op: "update_group", id: editingCluster.id, name: nm, color: stGroupColor, members: mems }, label("Group updated ✓", "그룹 수정됨 ✓"));
        } else {
          await runProjectPref({ op: "create_group", name: nm, color: stGroupColor, members: mems }, label("Group created ✓", "새 그룹 생성됨 ✓"));
        }
        stEditGroupId = ""; stGroupMembers = new Set(); stGroupColor = "";
        renderSettingsBody();
      };
      wrap.append(edBox);

      // Existing custom groups card
      const listCard = node("div", "settings-card");
      listCard.append(node("h3", "", label("My custom groups (" + customClusters.length + ")", "내가 만든 프로젝트 묶음 (" + customClusters.length + ")")));
      if (customClusters.length) {
        for (const c of customClusters) {
          const r = node("div", "settings-list-row");
          const left = node("div", "settings-row-info");
          const titleLine = node("div", "drawer-row-title-wrap");
          if (c.color) { const d = node("span", "cluster-color-dot"); d.dataset.color = c.color; titleLine.append(d); }
          titleLine.append(node("strong", "", c.name), node("span", "cluster-badge manual", c.members.length + label(" items", "개")));
          left.append(titleLine, node("small", "", c.members.map(m => names.get(m.key) || m.name).join(" · ")));
          const acts = node("div", "settings-row-actions");
          const eBtn = node("button", "qa-button", label("Edit", "편집")); eBtn.type = "button";
          eBtn.onclick = () => { stEditGroupId = c.id; stGroupMembers = new Set(c.members.map(m => m.key)); stGroupColor = c.color || ""; renderSettingsBody(); };
          const dBtn = node("button", "qa-button", label("Dissolve", "해체")); dBtn.type = "button";
          dBtn.onclick = () => void runProjectPref({ op: "delete_group", id: c.id }, label("Group dissolved ✓", "묶음 해체됨 ✓"));
          acts.append(eBtn, dBtn); r.append(left, acts); listCard.append(r);
        }
      } else {
        listCard.append(node("p", "model-help", label("Tip: You can also drag and drop any project card onto another in the Project Switcher to group them instantly.", "팁: 프로젝트 전환기에서 프로젝트 카드를 다른 카드 위로 드래그해서 놓으면 바로 하나로 묶여요.")));
      }
      const overrides = groups.filter(g => g.meta?.ungrouped || g.meta?.bucketOverride);
      if (overrides.length || customClusters.length) {
        const resetRow = node("div", "settings-reset-row");
        const resetAll = node("button", "qa-button", label("Reset all to automatic grouping", "모든 프로젝트 묶음을 자동으로 초기화"));
        resetAll.type = "button";
        resetAll.onclick = () => void runProjectPref({ op: "restore_auto" }, label("Restored automatic grouping ✓", "자동 묶음으로 초기화됨 ✓"));
        resetRow.append(resetAll); listCard.append(resetRow);
      }
      wrap.append(listCard);
      stBody.replaceChildren(wrap);
      return;
    }
    if (stTab === "chats") {
      const cf = loadChatFolders();
      const wrap = node("div", "settings-pane");
      const addForm = node("form", "settings-card");
      addForm.append(node("h3", "", stOpts.assignChatRoot
        ? label("Create folder & move conversation #", "새 폴더 만들고 대화 #") + stOpts.assignChatRoot + label("", " 넣기")
        : label("Create a conversation folder", "새 대화 폴더 만들기")));
      const row = node("div", "np-parent-row");
      const fIn = node("input"); fIn.maxLength = 32; fIn.required = true;
      fIn.placeholder = label("e.g. Bugs / QA, Architecture, Important…", "예: 버그/QA, 아키텍처, 아이디어…");
      const fAdd = node("button", "qa-primary", label("Add folder", "폴더 추가")); fAdd.type = "submit";
      row.append(fIn, fAdd); addForm.append(row);
      addForm.onsubmit = ev => {
        ev.preventDefault();
        const name = fIn.value.trim(); if (!name) return;
        const cur = loadChatFolders();
        const id = "f:" + Date.now().toString(36);
        cur.folders.push({ id, name });
        if (stOpts.assignChatRoot) {
          cur.assign[String(stOpts.assignChatRoot)] = id;
          delete stOpts.assignChatRoot;
        }
        saveChatFolders(cur);
        showToast(label("Folder created: ", "대화 폴더 생성됨 · ") + name);
        renderSettingsBody();
      };
      wrap.append(addForm);
      const listCard = node("div", "settings-card");
      listCard.append(node("h3", "", label("Folders in this project (" + cf.folders.length + ")", "이 프로젝트의 대화 폴더 (" + cf.folders.length + ")")));
      if (cf.folders.length) {
        for (const f of cf.folders) {
          const cnt = Object.values(cf.assign).filter(v => v === f.id).length;
          const r = node("div", "settings-list-row");
          const left = node("div", "settings-row-info");
          left.append(node("strong", "", "📁 " + f.name), node("small", "", cnt + label(" chat(s)", "개 대화")));
          const acts = node("div", "settings-row-actions");
          const del = node("button", "qa-button", label("Delete", "삭제")); del.type = "button";
          del.onclick = () => {
            const cur = loadChatFolders();
            cur.folders = cur.folders.filter(x => x.id !== f.id);
            for (const [k, v] of Object.entries(cur.assign)) if (v === f.id) delete cur.assign[k];
            if (activeChatFolder === f.id) activeChatFolder = "all";
            saveChatFolders(cur); renderSettingsBody();
          };
          acts.append(del); r.append(left, acts); listCard.append(r);
        }
      } else {
        listCard.append(node("p", "model-help", label("Tip: Drag any conversation in the chat list onto a folder pill (or ★ Starred) to organize chats.", "팁: 가운데 채팅 목록에서 대화를 드래그해 상단 폴더나 ★ 중요 버튼에 놓으면 바로 분류돼요.")));
      }
      wrap.append(listCard);
      stBody.replaceChildren(wrap);
      fIn.focus();
      return;
    }
    // Appearance & UX Preferences tab
    const wrap = node("div", "settings-pane");
    const card = node("div", "settings-card");
    card.append(node("h3", "", label("Appearance & Workspace Preferences", "화면 · 작업실 편의 설정")));
    const dark = document.documentElement.dataset.theme === "dark";
    const mkRow = (titleTxt, descTxt, ctrl) => {
      const r = node("div", "settings-list-row");
      const l = node("div", "settings-row-info");
      l.append(node("strong", "", titleTxt), node("small", "", descTxt));
      r.append(l, ctrl); return r;
    };
    const thBtn = node("button", "qa-button", dark ? label("Ledger Dark → Light", "다크 → 라이트 전환") : label("Studio Light → Dark", "라이트 → 다크 전환"));
    thBtn.type = "button"; thBtn.onclick = () => { applyTheme(dark ? "light" : "dark"); renderSettingsBody(); };
    card.append(mkRow(label("Color theme", "컬러 테마"), label("Switch between Studio Light and Ledger Dark.", "라이트 / Ledger 다크 테마를 전환해요."), thBtn));

    const scaleGroup = node("div", "settings-row-actions");
    for (const [val, txt] of [["92", label("Small", "작게")], ["100", label("Normal", "보통")], ["110", label("Large", "크게")]]) {
      const b = node("button", "drawer-tab", txt); b.type = "button";
      b.setAttribute("aria-pressed", String(fontScale === val));
      b.onclick = () => { fontScale = val; applyUiPrefs(); renderSettingsBody(); };
      scaleGroup.append(b);
    }
    card.append(mkRow(label("UI Font size", "글꼴 크기"), label("Adjust overall readability across panes.", "전체 패널의 기본 글꼴 크기를 조절해요."), scaleGroup));

    const compBtn = node("button", "qa-button", compactMode ? label("Compact: ON", "컴팩트: 켜짐") : label("Compact: OFF", "컴팩트: 꺼짐"));
    compBtn.type = "button"; compBtn.onclick = () => { compactMode = !compactMode; applyUiPrefs(); renderSettingsBody(); };
    card.append(mkRow(label("Compact density", "컴팩트 밀도"), label("Tighter padding to show more chats & messages on screen.", "여백을 줄여 더 많은 대화와 코드를 한 화면에 표시해요."), compBtn));

    const defTabSel = node("div", "settings-row-actions");
    const curDef = (() => { try { return localStorage.getItem("memdex.studio.defaultDrawerFilter") || "active"; } catch { return "active"; } })();
    for (const [val, txt] of [["active", label("Active only", "활성 프로젝트")], ["all", label("All", "전체")]]) {
      const b = node("button", "drawer-tab", txt); b.type = "button";
      b.setAttribute("aria-pressed", String(curDef === val));
      b.onclick = () => { try { localStorage.setItem("memdex.studio.defaultDrawerFilter", val); } catch {} drawerFilter = val; renderSettingsBody(); };
      defTabSel.append(b);
    }
    card.append(mkRow(label("Default project filter", "기본 프로젝트 탭"), label("Initial tab when opening the Project Switcher.", "프로젝트 전환기를 열 때 기본으로 보여줄 탭이에요."), defTabSel));

    const resetBtn = node("button", "qa-button", label("Reset panes", "패널 초기화")); resetBtn.type = "button";
    resetBtn.onclick = () => { layout = {}; applyLayout(); saveLayout(); document.dispatchEvent(new Event("studio-cmd-reset-compose")); showToast(label("Layout reset ✓", "레이아웃 초기화됨 ✓")); };
    card.append(mkRow(label("Split pane layout", "분할 패널 크기"), label("Reset Explorer, Chat List, Terminal, and Composer sizes.", "드래그로 조절한 모든 패널 크기를 기본값으로 되돌려요."), resetBtn));
    wrap.append(card);
    stBody.replaceChildren(wrap);
  }
  settingsBtn.onclick = () => openSettingsModal("projects");
  drawerManageBtn.onclick = () => { drawer.close(); openSettingsModal("projects"); };
  stClose.onclick = () => settingsDlg.close();
  settingsDlg.addEventListener("click", e => {
    if (e.target === settingsDlg) {
      const r = settingsDlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) settingsDlg.close();
    }
  });

  // Studio Skills Browser & Inspector Modal (Ctrl+Shift+S)
  const skillsDlg = node("dialog", "model-dialog skills-dialog");
  const skHead = node("div", "tab-heading"), skTitle = node("h2"), skActions = node("div", "skills-head-actions");
  const skScan = node("button", "qa-button"), skClose = node("button", "qa-button");
  skScan.type = skClose.type = "button";
  skActions.append(skScan, skClose); skHead.append(skTitle, skActions);
  const skBar = node("div", "skills-filter-bar"), skFind = node("input", "qa-search"),
        skOnlyLabel = node("label", "skills-check"), skOnly = node("input");
  skFind.type = "search"; skOnly.type = "checkbox";
  const skOnlyText = node("span"); skOnlyLabel.append(skOnly, skOnlyText);
  skBar.append(skFind, skOnlyLabel);
  const skBody = node("div", "skills-split"), skList = node("div", "skills-list scroll"), skDetail = node("div", "skills-detail scroll");
  skBody.append(skList, skDetail);
  const skStatus = node("p", "model-help"); skStatus.setAttribute("role", "status");
  skillsDlg.append(skHead, skBar, skBody, skStatus);
  document.body.append(skillsDlg);
  makeDialogInteractive(skillsDlg, skHead);
  let skRows = [], skSelected = null, skBusy = false;
  function renderSkillsList() {
    const q = skFind.value.trim().toLocaleLowerCase();
    const approvedOnly = skOnly.checked;
    const matched = skRows.filter(s => (!approvedOnly || s.approved) &&
      (s.name + " " + s.agent + " " + (s.description || "")).toLocaleLowerCase().includes(q));
    const shown = matched.slice(0, 150);
    const items = shown.map(s => {
      const b = node("button", "skill-row"); b.type = "button";
      b.setAttribute("aria-current", String(skSelected === s.id));
      const topLine = node("div", "skill-row-top");
      topLine.append(node("strong", "", s.name),
                     node("span", "skill-badge" + (s.approved ? " approved" : ""), s.approved ? label("Approved", "승인됨") : s.agent));
      b.append(topLine, node("small", "skill-desc", (s.agent ? s.agent + " · " : "") + (s.description || "")));
      b.onclick = () => void openSkillDetail(s.id);
      b.oncontextmenu = ev => {
        ev.preventDefault();
        openContextMenu(ev.clientX, ev.clientY, [
          { label: label("Inspect skill", "스킬 상세 보기"), run: () => void openSkillDetail(s.id) },
          { label: label("Copy approve command", "승인 명령어 복사"), run: () => copyClip("memdex skills approve " + s.name) },
          { label: label("Copy skill name", "스킬 이름 복사"), run: () => copyClip(s.name) },
        ]);
      };
      return b;
    });
    if (matched.length > shown.length) {
      items.push(node("p", "empty", label("Showing first 150 of " + matched.length + " — type to narrow results.", matched.length + "개 중 상위 150개 표시 — 검색어로 좁혀 보세요.")));
    }
    skList.replaceChildren(...(items.length ? items : [node("p", "empty", label("No matching skills.", "일치하는 스킬이 없어요."))]));
    skStatus.textContent = label(matched.length + " of " + skRows.length + " skill(s)", "총 " + skRows.length + "개 중 " + matched.length + "개 일치");
  }
  async function openSkillDetail(id) {
    skSelected = id; renderSkillsList();
    skDetail.replaceChildren(node("p", "empty", label("Loading skill…", "스킬 정보를 불러오는 중…")));
    try {
      const info = await api.read(api.token, "skills/show/" + id);
      if (skSelected !== id) return;
      const nodes = [
        node("h3", "", info.name),
        node("p", "small", [info.agent, info.origin, info.approved ? label("Approved ✓", "승인됨 ✓") : label("Unapproved (body withheld)", "미승인 (본문 숨김)")].filter(Boolean).join(" · ")),
        node("p", "skill-detail-desc", info.description || ""),
      ];
      if (info.sha) nodes.push(node("p", "small", "SHA-256 · " + info.sha.slice(0, 16) + "…"));
      const btns = node("div", "diff-actions");
      if (info.approved && info.body) {
        const useBtn = node("button", "qa-primary diff-apply", label("Insert rubric into chat", "승인된 스킬을 대화 입력창에 삽입"));
        useBtn.type = "button";
        useBtn.onclick = () => {
          document.dispatchEvent(new CustomEvent("studio-cmd-insert-text", {
            detail: "[Skill rubric: " + info.name + "]\n" + info.body.slice(0, 3500) + "\n\n"
          }));
          skillsDlg.close();
        };
        btns.append(useBtn);
      } else {
        const cmd = "memdex skills approve " + info.name;
        const copyApprove = node("button", "qa-button", label("Copy CLI approve command", "CLI 승인 명령어 복사"));
        copyApprove.type = "button";
        copyApprove.onclick = () => copyClip(cmd);
        btns.append(copyApprove);
      }
      nodes.push(btns);
      if (info.hazards?.length) {
        nodes.push(node("p", "compose-error", label("Hazard findings: ", "주의 항목: ") + info.hazards.length));
      }
      if (info.approved && info.body) {
        nodes.push(node("pre", "code-pre", info.body));
      } else {
        nodes.push(node("p", "model-help", label("Run `memdex skills inspect " + info.name + "` then `memdex skills approve " + info.name + "` in Terminal to approve this bundle.",
          "터미널에서 `memdex skills inspect " + info.name + "` 확인 후 `memdex skills approve " + info.name + "`로 승인하면 본문과 채팅 삽입을 사용할 수 있어요.")));
      }
      skDetail.replaceChildren(...nodes);
    } catch (err) {
      skDetail.replaceChildren(node("p", "compose-error", err.message || String(err)));
    }
  }
  async function openSkillsModal() {
    skTitle.textContent = label("Skills Registry", "스킬 레지스트리");
    skScan.textContent = label("Scan skills", "스킬 스캔"); skClose.textContent = label("Close", "닫기");
    skFind.placeholder = label("Search skills by name, agent, or description…", "스킬 이름·에이전트·설명 검색…");
    skOnlyText.textContent = label("Approved only", "승인된 스킬만");
    skFind.value = ""; skSelected = null;
    skList.replaceChildren(node("p", "empty", label("Loading skills…", "스킬 목록을 불러오는 중…")));
    skDetail.replaceChildren(node("p", "empty", label("Select a skill to inspect.", "왼쪽에서 스킬을 선택하세요.")));
    if (!skillsDlg.open) skillsDlg.showModal(); skFind.focus();
    try {
      skRows = await api.read(api.token, "skills/list");
      renderSkillsList();
    } catch (err) {
      skList.replaceChildren(node("p", "compose-error", err.message || String(err)));
    }
  }
  skillsBtn.onclick = openSkillsModal;
  skClose.onclick = () => skillsDlg.close();
  skillsDlg.addEventListener("click", e => {
    if (e.target === skillsDlg) {
      const r = skillsDlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) skillsDlg.close();
    }
  });
  skFind.oninput = renderSkillsList; skOnly.onchange = renderSkillsList;
  skScan.onclick = async () => {
    if (skBusy) return;
    skBusy = true; skScan.disabled = true;
    skStatus.textContent = label("Scanning local & project skills…", "로컬·프로젝트 스킬을 스캔하는 중…");
    try {
      const rep = await api.write(api.token, "skills/scan", {});
      skRows = await api.read(api.token, "skills/list");
      renderSkillsList();
      skStatus.textContent = label("Scanned · found " + rep.found + ", updated " + rep.updated, "스캔 완료 · 신규 " + rep.found + ", 갱신 " + rep.updated);
    } catch (err) {
      skStatus.textContent = err.message || String(err);
    } finally { skBusy = false; skScan.disabled = false; }
  };

  // Command Palette (Ctrl+K / Ctrl+Shift+P)
  const palette = node("dialog", "cmd-palette"), palInput = node("input", "cmd-input"),
        palList = node("div", "cmd-list"), palFoot = node("div", "cmd-foot");
  palInput.type = "search"; palInput.autocomplete = "off"; palList.setAttribute("role", "listbox");
  palList.id="studio-search-results";palInput.setAttribute("role","combobox");
  palInput.setAttribute("aria-controls",palList.id);palInput.setAttribute("aria-autocomplete","list");
  palInput.setAttribute("aria-expanded","true");palInput.maxLength=200;
  palette.append(palInput, palList, palFoot); document.body.append(palette);
  let palItems = [], palIdx = 0, chatHits = [], searchTicket = 0, searchTimer, searchStatus = "";
  async function openConversationHit(hit) {
    if(el("compose-body")?.readOnly)return;
    const originalSelection=selected, ticket=searchTicket;
    try {
      const result=await api.read(api.token,"thread/"+hit.id);
      if(ticket!==searchTicket || selected!==originalSelection || el("compose-body")?.readOnly)return;
      const latest=result.messages.at(-1);
      if(!latest)throw Error(label("Conversation unavailable","대화를 열 수 없어요."));
      ensureConversationsView();
      if(studioModelTab)document.dispatchEvent(new CustomEvent("studio-switch-source",{detail:"memdex"}));
      if(!window.studioChatFilter(hit.root)){activeChatFolder=window.studioChatAlert?.(hit.root)?"alerts":"all";renderChatFolderBar();}
      el("search").value="";scope={type:"all"};studioNewChat=false;
      history.set(latest.id,{...latest,body:latest.body.slice(0,240)});
      choose(latest.id);pane("reader");render();
      document.dispatchEvent(new CustomEvent("studio-open-chat",{detail:latest}));
      await readThread(latest.id,false);
      if(selected!==latest.id)return;
      el("entry-"+hit.id)?.scrollIntoView({block:"start", container:"nearest"});
      const composer=el("compose-body");
      if(composer?.getClientRects().length)composer.focus({preventScroll:true});
      else {el("reader-heading").tabIndex=-1;el("reader-heading").focus({preventScroll:true});}
    }catch(err){showToast(String(err.message || err));}
  }
  function searchConversations(){
    const query=palInput.value.trim(), ticket=++searchTicket;
    clearTimeout(searchTimer);chatHits=[];palIdx=0;searchStatus="";
    if(query){
      searchStatus=label("Searching conversations…","대화 검색 중…");
      searchTimer=setTimeout(async()=>{
        try{
          const hits=await api.read(api.token,"message/search?"+encodeURIComponent(query));
          if(ticket!==searchTicket || !palette.open)return;
          chatHits=hits;searchStatus="";
        }catch{
          if(ticket!==searchTicket || !palette.open)return;
          searchStatus=label("Couldn't search conversations.","대화를 검색하지 못했어요.");
        }
        const activeId=palItems[palIdx]?.id;
        drawPalette(palInput.dataset.navigated ? activeId : null);
      },150);
    }
    delete palInput.dataset.navigated;drawPalette();
  }
  let palGoto = false;
  function gotoItems() {
    const items = [];
    for (const task of (data.tasks || []).slice(0, 300)) {
      items.push({id:"task:"+task.id, group:label("Task","작업"), title:"#"+task.id+" "+task.title, hint:t(task.status),
                  run:()=>{ensureConversationsView();setScope("task",task.id);}});
    }
    for (const seat of data.team || []) {
      items.push({id:"seat:"+seat.role, group:label("Seat","자리"), title:seat.role+" · "+seat.agent, hint:seat.model || "",
                  run:()=>{ensureConversationsView();setScope("seat",seat.role);}});
    }
    return items;
  }
  function paletteCommands() {
    const dark = document.documentElement.dataset.theme === "dark";
    const cmds = [
      {id:"organize-projects", group:label("Projects","프로젝트"), title:label("Organize projects · preview and undo","프로젝트 정리 · 미리보기와 되돌리기"), hint:"", run:()=>document.dispatchEvent(new Event("studio-open-organize"))},
      {id:"project-memory", group:label("Memory","기억"), title:label("Search project memory · collect local AI history","프로젝트 기억 검색 · 로컬 AI 기록 수집"), hint:"", run:()=>document.dispatchEvent(new Event("studio-open-memory"))},
      {id:"ide-history", group:label("Views","화면"), title:label("Browse all IDE history","모든 IDE 대화 기록 찾기"), hint:"", run:()=>{ensureConversationsView();document.dispatchEvent(new CustomEvent("studio-switch-source",{detail:"all"}));}},
      {id:"new-chat", group:label("Chat","대화"), title:label("New AI chat","새 AI 대화 시작"), hint:"Ctrl+N", run:()=>{ensureConversationsView();document.dispatchEvent(new Event("studio-cmd-new-chat"));}},
      {id:"attach-file", group:label("Chat","대화"), title:label("Attach project file","프로젝트 파일 첨부"), hint:"@", run:()=>{ensureConversationsView();document.dispatchEvent(new Event("studio-cmd-attach-file"));}},
      {id:"slash-menu", group:label("Chat","대화"), title:label("Insert prompt template (/review, /fix, …)","프롬프트 템플릿 삽입 (/review, /fix 등)"), hint:"Ctrl+/", run:()=>{ensureConversationsView();document.dispatchEvent(new Event("studio-cmd-slash-menu"));}},
      {id:"skills", group:label("Skills","스킬"), title:label("Browse & scan Skills Registry","스킬 레지스트리 열기·스캔"), hint:"Ctrl+Shift+S", run:toggleSkills},
      {id:"model-details", group:label("Models","모델"), title:label("Select Gemini 4 Neon / Antigravity / AI model details","Gemini 4 Neon·Antigravity·세부 모델 선택"), hint:"Ctrl+M", run:()=>{ensureConversationsView();document.dispatchEvent(new Event("studio-cmd-model-details"));}},
      {id:"add-tab", group:label("Models","모델"), title:label("Add Gemini / Antigravity / model tab","Gemini·Antigravity·모델 탭 추가"), hint:"", run:()=>{ensureConversationsView();document.dispatchEvent(new Event("studio-open-tab-manager"));}},
      {id:"add-model", group:label("Models","모델"), title:label("Connect custom model or API key","커스텀 모델 / API 키 연결"), hint:"", run:()=>{ensureConversationsView();document.dispatchEvent(new Event("studio-cmd-add-model"));}},
      {id:"tab-antigravity", group:label("Models","모델"), title:label("Open Antigravity (Gemini 4 Neon) chat","Antigravity (Gemini 4 Neon) 대화 열기"), hint:"", run:()=>{ensureConversationsView();document.dispatchEvent(new CustomEvent("studio-switch-source",{detail:"model:antigravity"}));}},
      {id:"tab-gemini", group:label("Models","모델"), title:label("Open Gemini chat","Gemini 대화 열기"), hint:"", run:()=>{ensureConversationsView();document.dispatchEvent(new CustomEvent("studio-switch-source",{detail:"model:gemini"}));}},
      {id:"tab-memdex", group:label("Views","화면"), title:label("All Memdex conversations","전체 Memdex 대화"), hint:"", run:()=>{ensureConversationsView();document.dispatchEvent(new CustomEvent("studio-switch-source",{detail:"memdex"}));}},
      {id:"view-msg", group:label("Views","화면"), title:label("Open Conversations","대화 화면 열기"), hint:"Alt+1", run:()=>el("view-messages").click()},
      {id:"view-qa", group:label("Views","화면"), title:label("Open Review Studio (QA)","QA 리뷰 스튜디오 열기"), hint:"Alt+2", run:()=>el("view-qa").click()},
      {id:"search-chats", group:label("Views","화면"), title:label("Search project chats","프로젝트 대화 검색"), hint:"Ctrl+Shift+F", run:()=>{ensureConversationsView();pane("feed");el("search")?.focus();el("search")?.select();}},
      {id:"toggle-sidebar", group:label("IDE","IDE"), title:sidebarCollapsed ? label("Show Explorer sidebar","탐색기 사이드바 보이기") : label("Hide Explorer sidebar","탐색기 사이드바 숨기기"), hint:"Ctrl+B", run:toggleSidebar},
      {id:"palette", group:label("IDE","IDE"), title:label("Open command palette","명령 팔레트 열기"), hint:"Ctrl+K / Ctrl+Shift+P", run:openPalette},
      {id:"toggle-term", group:label("IDE","IDE"), title:label("Toggle Integrated Terminal","통합 터미널 열기/닫기"), hint:"Ctrl+` / Ctrl+J", run:toggleTerminal},
      {id:"reset-layout", group:label("IDE","IDE"), title:label("Reset split pane layout","패널 크기 레이아웃 초기화"), hint:"", run:()=>{layout={};applyLayout();saveLayout();document.dispatchEvent(new Event("studio-cmd-reset-compose"));showToast(label("Layout reset","레이아웃 초기화됨"));}},
      {id:"toggle-theme", group:label("IDE","IDE"), title:dark ? label("Switch to Studio Light theme","Studio 라이트 테마로 전환") : label("Switch to Ledger Dark theme","Ledger 다크 테마로 전환"), hint:"", run:()=>applyTheme(dark?"light":"dark")},
      {id:"settings", group:label("IDE","IDE"), title:label("Settings & Custom Group Manager","설정 · 프로젝트·대화 그룹 관리"), hint:"Ctrl+,", run:()=>openSettingsModal("projects")},
      {id:"notifs", group:label("IDE","IDE"), title:label("Toggle Notifications Center","알림 센터 열기/닫기"), hint:"", run:()=>bellBtn.click()},
      {id:"chat-folders", group:label("Chat","대화"), title:label("Manage conversation folders","대화 폴더 관리"), hint:"", run:()=>openSettingsModal("chats")},
      {id:"new-project", group:label("Projects","프로젝트"), title:label("Create new project…","새 프로젝트 만들기…"), hint:"Ctrl+Shift+N", run:openNewProjectModal},
      {id:"new-task", group:label("Projects","프로젝트"), title:label("Create new task…","새 작업 만들기…"), hint:"", run:openQuickTaskModal},
      {id:"projects", group:label("Projects","프로젝트"), title:label("Open project switcher","프로젝트 전환기 열기"), hint:"Ctrl+Shift+O", run:()=>{closeOtherModals(drawer);projectButton.click();}},
      {id:"open-folder", group:label("Projects","프로젝트"), title:label("Open local folder…","로컬 폴더 열기…"), hint:"", run:()=>folder.click()},
      ...(current?.folder ? [{id:"reveal-folder", group:label("Projects","프로젝트"), title:label("Reveal current folder in Explorer","탐색기에서 현재 폴더 열기"), hint:"", run:()=>api.revealFolder().catch(error)}] : []),
      {id:"copy-thread", group:label("Chat","대화"), title:label("Copy full conversation as Markdown","현재 대화 전체 Markdown 복사"), hint:"", run:()=>copyThreadBtn.click()},
      {id:"pause", group:label("IDE","IDE"), title:label("Pause / Resume live updates","실시간 갱신 일시정지 / 재개"), hint:"", run:()=>el("pause").click()},
      {id:"lang", group:label("IDE","IDE"), title:label("Switch language (EN / 한국어)","언어 전환 (EN / 한국어)"), hint:"", run:()=>el("language").click()},
    ];
    for (const c of buildProjectClusters().filter(x => x.bucket === "active").slice(0, 18)) {
      if (c.primary.key !== current?.key) {
        const hint = [c.pinned ? "★" : "", c.members.length > 1 ? label(c.members.length + " grouped", c.members.length + "개 묶음") : "", c.stack.join(" · ") || c.primary.key].filter(Boolean).join(" · ");
        cmds.push({id:"proj:"+c.primary.key, group:label("Switch Project","프로젝트 전환"), title:c.name, hint, run:()=>switchTo(c.primary.key)});
      }
    }
    if (palGoto) return [...gotoItems(), ...cmds.filter(c => c.id.startsWith("proj:"))];
    cmds.push(...gotoItems());
    return cmds;
  }
  function drawPalette(keepId) {
    const q = palInput.value.trim().toLocaleLowerCase();
    palItems = paletteCommands().filter(c => (c.title + " " + c.group + " " + c.hint).toLocaleLowerCase().includes(q));
    const providers={codex:"Codex",claude:"Claude",antigravity:"Antigravity",gemini:"Gemini"};
    const chats=chatHits.map(hit=>hit.source
      ? {id:hit.id,group:providers[hit.source] || hit.source,title:hit.title,hint:label("IDE history","IDE 기록"),
         run:()=>document.dispatchEvent(new CustomEvent("studio-open-local-chat",{detail:hit.id}))}
      : {id:"chat:"+hit.root,group:label("Conversation","대화"),title:hit.title,
         excerpt:hit.excerpt,hint:"#"+hit.root,run:()=>void openConversationHit(hit)});
    palItems.unshift(...chats);
    if(keepId)palIdx=Math.max(0,palItems.findIndex(item=>item.id===keepId));
    if (palIdx >= palItems.length) palIdx = 0;
    palList.replaceChildren(...(palItems.length ? palItems.map((c, i) => {
      const b = node("button", "cmd-item"); b.type = "button"; b.setAttribute("role", "option");
      b.setAttribute("aria-selected", String(i === palIdx));
      b.id="studio-result-"+i;b.tabIndex=-1;
      const text=node("span","cmd-text");
      text.append(node("span","cmd-title",c.title));
      if(c.excerpt && c.excerpt!==c.title)text.append(node("small","cmd-excerpt",c.excerpt));
      b.append(node("span", "cmd-group", c.group), text,
               c.hint ? node("kbd", "cmd-hint", c.hint) : "");
      b.onclick = () => { palette.close(); c.run(); };
      return b;
    }) : [node("p", "empty", searchStatus || label("No results in this project.", "이 프로젝트에서 찾지 못했어요."))]));
    if(palItems.length)palInput.setAttribute("aria-activedescendant","studio-result-"+palIdx);
    else palInput.removeAttribute("aria-activedescendant");
    palList.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }
  function openPalette(event, goto = false) {
    palGoto = goto;
    palInput.value = ""; palIdx = 0;
    clearTimeout(searchTimer);++searchTicket;chatHits=[];searchStatus="";
    palInput.placeholder = goto ? label("Go to a task (#12), seat, chat or project","작업(#12), 자리, 대화, 프로젝트로 이동")
                                : label("Search chats, commands or projects","대화 내용, 명령, 프로젝트 검색");
    palInput.setAttribute("aria-label",palInput.placeholder);palette.setAttribute("aria-label",palInput.placeholder);
    drawPalette(); if (!palette.open) palette.showModal(); palInput.focus();
  }
  paletteBtn.onclick = openPalette;
  palInput.oninput = searchConversations;
  palInput.onkeydown = e => {
    if(e.isComposing || e.keyCode===229)return;
    if(["ArrowDown","ArrowUp"].includes(e.key))palInput.dataset.navigated="true";
    if (e.key === "ArrowDown" && palItems.length) { e.preventDefault(); palIdx = (palIdx + 1) % palItems.length; drawPalette(); }
    else if (e.key === "ArrowUp" && palItems.length) { e.preventDefault(); palIdx = (palIdx - 1 + palItems.length) % palItems.length; drawPalette(); }
    else if (e.key === "Enter" && palItems[palIdx]) { e.preventDefault(); const item = palItems[palIdx]; palette.close(); item.run(); }
  };
  palette.onclick = e => { if (e.target === palette) palette.close(); };

  // Global IDE keyboard shortcuts (capture phase + e.code so Korean IME & dialogs never break shortcuts)
  function closeOtherModals(except) {
    for (const d of document.querySelectorAll("dialog[open]")) {
      if (d !== except) { try { d.close(); } catch {} }
    }
  }
  function ensureConversationsView() {
    if (el("qa-workspace") && !el("qa-workspace").hidden) el("view-messages")?.click();
    if (document.body.classList.contains("studio-ide")) {
      document.dispatchEvent(new CustomEvent("studio-switch-source", { detail: "memdex" }));
    }
  }
  function togglePalette() {
    closeContextMenu(false);
    if (palette.open) { palette.close(); return; }
    closeOtherModals(palette);
    openPalette();
  }
  function toggleSkills() {
    closeContextMenu(false);
    if (skillsDlg.open) { skillsDlg.close(); return; }
    closeOtherModals(skillsDlg);
    void openSkillsModal();
  }
  function toggleSidebar() {
    sidebarCollapsed = !sidebarCollapsed;
    applySidebar();
    showToast(sidebarCollapsed ? label("Explorer hidden (Ctrl+B)", "탐색기 숨김 (Ctrl+B)") : label("Explorer shown (Ctrl+B)", "탐색기 표시 (Ctrl+B)"));
  }
  function toggleTerminal() {
    closeContextMenu(false);
    if (toggle.disabled) {
      showToast(label("Open a local project folder to use Terminal.", "터미널을 사용하려면 로컬 프로젝트 폴더를 열어 주세요."));
      return;
    }
    toggle.click();
  }
  window.addEventListener("keydown", e => {
    const mod = e.ctrlKey || e.metaKey;
    const code = e.code || "";
    const key = (e.key || "").toLowerCase();
    if (!mod && !e.altKey && !e.shiftKey && code === "F1") {
      e.preventDefault(); e.stopPropagation(); togglePalette(); return;
    }
    if (e.altKey && !mod && !e.shiftKey) {
      if (code === "Digit1") { e.preventDefault(); e.stopPropagation(); el("view-messages")?.click(); return; }
      if (code === "Digit2") { e.preventDefault(); e.stopPropagation(); el("view-qa")?.click(); return; }
    }
    if (mod && e.altKey && !e.shiftKey && (code === "KeyB" || key === "b")) {
      e.preventDefault(); e.stopPropagation(); toggleSide(); return;
    }
    if (!mod || e.altKey) return;
    if ((!e.shiftKey && (code === "KeyK" || key === "k")) || (e.shiftKey && (code === "KeyP" || key === "p"))) {
      e.preventDefault(); e.stopPropagation(); togglePalette(); return;
    }
    if (!e.shiftKey && (code === "KeyP" || key === "p")) {
      e.preventDefault(); e.stopPropagation();
      closeContextMenu(false);
      if (palette.open) palette.close(); else { closeOtherModals(palette); openPalette(null, true); }
      return;
    }
    if (e.shiftKey && (code === "KeyS" || key === "s")) {
      e.preventDefault(); e.stopPropagation(); toggleSkills(); return;
    }
    if (e.shiftKey && (code === "KeyN" || key === "n")) {
      e.preventDefault(); e.stopPropagation();
      if (newProjDlg.open) newProjDlg.close(); else openNewProjectModal();
      return;
    }
    if (e.shiftKey && (code === "KeyO" || key === "o")) {
      e.preventDefault(); e.stopPropagation();
      if (drawer.open) drawer.close(); else { closeOtherModals(drawer); projectButton.click(); }
      return;
    }
    if (e.shiftKey && (code === "KeyF" || key === "f")) {
      e.preventDefault(); e.stopPropagation();
      closeOtherModals(null); ensureConversationsView();
      pane("feed"); el("search")?.focus(); el("search")?.select();
      return;
    }
    if (e.shiftKey) return;
    if (code === "KeyB" || key === "b") {
      e.preventDefault(); e.stopPropagation(); toggleSidebar(); return;
    }
    if (code === "Backquote" || key === "`" || code === "KeyJ" || key === "j") {
      e.preventDefault(); e.stopPropagation(); toggleTerminal(); return;
    }
    if (code === "KeyM" || key === "m") {
      e.preventDefault(); e.stopPropagation();
      closeOtherModals(null); ensureConversationsView();
      document.dispatchEvent(new Event("studio-cmd-model-details")); return;
    }
    if ((code === "KeyN" || key === "n") && !e.target?.closest?.(".xterm")) {
      e.preventDefault(); e.stopPropagation();
      closeOtherModals(null); ensureConversationsView();
      document.dispatchEvent(new Event("studio-cmd-new-chat")); return;
    }
    if (code === "Comma" || key === ",") {
      e.preventDefault(); e.stopPropagation();
      if (settingsDlg.open) settingsDlg.close(); else openSettingsModal("projects");
      return;
    }
    if (code === "Slash" || key === "/") {
      e.preventDefault(); e.stopPropagation();
      closeOtherModals(null); ensureConversationsView();
      document.dispatchEvent(new Event("studio-cmd-slash-menu")); return;
    }
  }, true);
  document.addEventListener("studio-open-palette", togglePalette);
  document.addEventListener("studio-open-skills", toggleSkills);
  document.addEventListener("studio-toggle-sidebar", toggleSidebar);
  document.addEventListener("studio-toggle-terminal", toggleTerminal);

  // The keyboard guide lives inside the palette and follows the current language.
  function renderStatusShortcuts() {
    palFoot.textContent = label("↑↓ Navigate · Enter Run · Esc Close", "↑↓ 이동 · Enter 실행 · Esc 닫기");
  }
  // Side panel: one docked area on the right with tabs for the selected task, the team and the ledger history.
  const side = node("aside", "studio-side"); side.hidden = true;
  const sideTabs = node("div", "side-tabs"); sideTabs.setAttribute("role", "tablist");
  const sideBody = node("div", "side-body"); sideBody.setAttribute("role", "tabpanel"); sideBody.id = "studio-side-body"; sideBody.tabIndex = 0;
  const sideClose = node("button", "side-close", "×"); sideClose.type = "button";
  const sideHead = node("div", "side-head"); sideHead.append(sideTabs, sideClose);
  side.append(sideHead, sideBody);
  const sideNames = {task:["Task","작업"], team:["Team","팀"], history:["History","이력"]};
  let sideTab = "task", sideOpen = false;
  try {
    const saved = JSON.parse(localStorage.getItem("memdex.studio.side.v1") || "{}");
    if (sideNames[saved.tab]) sideTab = saved.tab;
    sideOpen = Boolean(saved.open);
  } catch {}
  const sideButtons = new Map();
  for (const id of Object.keys(sideNames)) {
    const b = node("button", "side-tab"); b.type = "button"; b.setAttribute("role", "tab"); b.id = "studio-side-tab-" + id;
    b.setAttribute("aria-controls", sideBody.id);
    b.onclick = () => { sideTab = id; drawSide(); saveSide(); };
    b.onkeydown = e => {
      const ids = Object.keys(sideNames), at = ids.indexOf(id);
      const next = e.key === "ArrowRight" ? ids[(at + 1) % ids.length] : e.key === "ArrowLeft" ? ids[(at + ids.length - 1) % ids.length] : "";
      if (!next) return;
      e.preventDefault(); sideTab = next; drawSide(); saveSide(); sideButtons.get(next).focus();
    };
    sideButtons.set(id, b); sideTabs.append(b);
  }
  function saveSide() { try { localStorage.setItem("memdex.studio.side.v1", JSON.stringify({tab:sideTab, open:sideOpen})); } catch {} }
  function sideSection(title, rows, empty) {
    const box = node("section", "side-section");
    box.append(node("h3", "", title + " · " + rows.length));
    if (rows.length) { const list = node("ul", "side-list"); list.append(...rows); box.append(list); }
    else box.append(node("p", "empty", empty));
    return box;
  }
  function sideTaskRow(task) {
    const li = node("li"), b = node("button", "side-row"); b.type = "button";
    b.append(stateMark(task.status), node("span", "small", "#" + task.id), node("span", "side-row-name", task.title));
    b.title = "#" + task.id + " · " + task.title + " · " + t(task.status);
    b.onclick = () => { ensureConversationsView(); setScope("task", task.id); };
    li.append(b); return li;
  }
  function drawSide() {
    for (const [id, b] of sideButtons) {
      b.textContent = label(...sideNames[id]);
      b.setAttribute("aria-selected", String(id === sideTab)); b.tabIndex = id === sideTab ? 0 : -1;
    }
    sideTabs.setAttribute("aria-label", label("Details", "세부 패널"));
    side.setAttribute("aria-label", label("Details", "세부 패널"));
    sideClose.title = label("Close panel (Ctrl+Alt+B)", "패널 닫기 (Ctrl+Alt+B)"); sideClose.setAttribute("aria-label", sideClose.title);
    sideBody.setAttribute("aria-labelledby", "studio-side-tab-" + sideTab);
    if (!sideOpen) return;
    const keep = sideBody.scrollTop, tasks = data.tasks || [], parts = [];
    if (sideTab === "task") {
      const picked = scope.type === "task" && tasks.find(task => task.id === scope.key);
      if (picked) {
        const back = node("button", "side-back", "← " + label("All tasks", "작업 전체")); back.type = "button";
        back.onclick = () => setScope("all");
        parts.push(back, node("h3", "side-title", "#" + picked.id + " " + picked.title), taskCard(picked));
      } else {
        const of = status => tasks.filter(task => task.status === status).map(sideTaskRow);
        parts.push(sideSection(label("Awaiting a check", "확인 대기"), of("reported"), label("No report is waiting.", "확인을 기다리는 보고가 없어요.")),
                   sideSection(label("Blocked", "차단됨"), of("blocked"), label("Nothing is blocked.", "차단된 작업이 없어요.")),
                   sideSection(label("In progress", "진행 중"), of("in_progress"), label("Nothing is in progress.", "진행 중인 작업이 없어요.")),
                   sideSection(label("To do", "할 일"), of("todo"), label("Nothing is waiting to start.", "시작을 기다리는 작업이 없어요.")),
                   sideSection(label("Checked", "확인 끝남"), [...of("self_verified"), ...of("verified")], label("Nothing has been checked yet.", "확인이 끝난 작업이 아직 없어요.")));
        // Dropped work is shown only when there is some: closed as not needed, never counted as checked.
        if (of("dropped").length) parts.push(sideSection(label("Dropped", "폐기"), of("dropped"), ""));
      }
    } else if (sideTab === "team") {
      const seats = data.team || [];
      if (!seats.length) parts.push(node("p", "empty", label("No seats yet. Add one with: memdex team set <role> <agent>", "아직 자리가 없어요. memdex team set <역할> <에이전트>로 추가하세요.")));
      for (const seat of seats) {
        const box = node("section", "side-section side-seat"), head = node("button", "side-row"); head.type = "button";
        head.append(seatChip(seat, false), node("span", "side-row-name", seat.agent + (seat.model ? " · " + seat.model : "")));
        head.onclick = () => { ensureConversationsView(); setScope("seat", seat.role); };
        box.append(head);
        for (const line of [seat.does, seatGuide(seat), t(seat.launched ? "seatLaunched" : "seatOwn")]) {
          if (line) box.append(node("p", "side-fact", line));
        }
        const open = tasks.filter(task => seat.tasks.includes(task.id)).map(sideTaskRow);
        if (open.length) { const list = node("ul", "side-list"); list.append(...open); box.append(list); }
        else box.append(node("p", "side-fact side-dim", t("seatTasks") + " · " + t("seatNone")));
        parts.push(box);
      }
    } else {
      const events = (data.events || []).slice(0, 80);
      if (!events.length) parts.push(node("p", "empty", label("Nothing has happened on the task ledger yet.", "작업 장부에 아직 기록이 없어요.")));
      else {
        const list = node("ol", "side-list side-events");
        for (const event of events) {
          const li = node("li"), b = node("button", "side-row side-event"); b.type = "button"; b.dataset.action = event.action;
          const what = event.action === "assign" ? event.actor + " → " + event.detail.replace(/^assigned to /, "") + " · " + t("handover")
                                                 : event.actor + " · " + t("ev_" + event.action);
          b.append(node("span", "small", "#" + event.task + " · " + date(event.at)), node("span", "side-row-name", what));
          b.title = [date(event.at, true), event.detail].filter(Boolean).join(" · ");
          b.onclick = () => { ensureConversationsView(); setScope("task", event.task); sideTab = "task"; drawSide(); saveSide(); };
          li.append(b); list.append(li);
        }
        parts.push(list);
      }
    }
    sideBody.replaceChildren(...parts); sideBody.scrollTop = keep;
  }
  function applySide(focus) {
    side.hidden = !sideOpen;
    document.body.classList.toggle("studio-side-on", sideOpen);
    railButtons.get("side")?.setAttribute("aria-pressed", String(sideOpen));
    drawSide(); saveSide();
    if (window.memdexStudio && typeof feed === "function") feed();
    if (focus && sideOpen) sideButtons.get(sideTab).focus();
  }
  function toggleSide() { sideOpen = !sideOpen; applySide(true); if (!sideOpen) railButtons.get("side")?.focus(); }
  window.studioSideOpen = () => sideOpen;
  sideClose.onclick = toggleSide;
  side.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); toggleSide(); } });
  document.addEventListener("memdex-render", drawSide);
  document.body.append(side);
  // Activity rail: one place on the left for the screens that used to sit in the app bar, the Tools menu and shortcuts.
  const rail = node("nav", "studio-rail");
  const railIcons = {
    chat:"M4 5h16v11H9l-5 4z", review:"M5 4h14v16H5zM8.5 12l2.5 2.5 4.5-5", explorer:"M4 5h6v6H4zM14 5h6v6h-6zM4 15h6v4H4zM14 15h6v4h-6z",
    goto:"M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5 20 20", memory:"M6 4h12v16l-6-4-6 4z",
    side:"M4 5h16v14H4zM14.5 5v14",
    skills:"M12 3l2.6 5.6L20 9.5l-4 4 1 6-5-2.8L7 19.5l1-6-4-4 5.4-.9z", terminal:"M4 5h16v14H4zM7.5 9.5l3 2.5-3 2.5M12.5 15h4",
    settings:"M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"
  };
  const railItems = [
    {id:"chat", en:"Chats", ko:"대화", run:() => el("view-messages").click()},
    {id:"review", en:"Review studio", ko:"QA 리뷰", run:() => el("view-qa").click()},
    {id:"explorer", en:"Tasks, team and sessions (Ctrl+B)", ko:"작업·팀·세션 (Ctrl+B)", run:() => { ensureConversationsView(); toggleSidebar(); }},
    {id:"goto", en:"Go to… (Ctrl+P)", ko:"이동… (Ctrl+P)", run:() => { closeOtherModals(palette); openPalette(null, true); }},
    {id:"memory", en:"Project memory", ko:"프로젝트 기억", run:() => document.dispatchEvent(new Event("studio-open-memory"))},
    {id:"skills", en:"Skills (Ctrl+Shift+S)", ko:"스킬 (Ctrl+Shift+S)", run:toggleSkills},
    {id:"terminal", en:"Terminal (Ctrl+`)", ko:"터미널 (Ctrl+`)", run:toggleTerminal},
    {id:"side", en:"Details panel: task, team, history (Ctrl+Alt+B)", ko:"세부 패널: 작업·팀·이력 (Ctrl+Alt+B)", run:() => toggleSide()},
    {id:"settings", en:"Settings (Ctrl+,)", ko:"설정 (Ctrl+,)", run:() => openSettingsModal("projects"), last:true}
  ];
  const railButtons = new Map();
  for (const item of railItems) {
    const b = node("button", "rail-btn" + (item.last ? " rail-last" : "")); b.type = "button"; b.dataset.rail = item.id;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", railIcons[item.id]); svg.append(path); b.append(svg);
    b.onclick = () => { item.run(); syncRail(); };
    railButtons.set(item.id, b); rail.append(b);
  }
  function syncRail() {
    const review = document.body.classList.contains("qa-open");
    railButtons.get("chat").setAttribute("aria-current", String(!review));
    railButtons.get("review").setAttribute("aria-current", String(review));
    for (const item of railItems) {
      const text = label(item.en, item.ko), b = railButtons.get(item.id);
      b.title = text; b.setAttribute("aria-label", text);
    }
    rail.setAttribute("aria-label", label("Activity", "활동 막대"));
    drawSide();
  }
  document.body.prepend(rail);
  document.body.classList.add("studio-rail-on");
  new MutationObserver(syncRail).observe(document.body, {attributes:true, attributeFilter:["class"]});
  el("language")?.addEventListener("click", () => setTimeout(syncRail));
  syncRail();
  applySide(false);
  function error(err) { (drawer.open ? drawerError : notice).textContent = err.message || String(err); }
  function labels() {
    triggerLabel.textContent=label("Projects","프로젝트");
    projectName.textContent=names.get(current?.key) || data.project || label("Choose a project","프로젝트 선택");
    projectButton.title=current?.key || triggerLabel.textContent;
    drawerTitle.textContent=label("Projects","프로젝트");drawerManageBtn.textContent=label("⚙ Groups","⚙ 묶음 설정");close.textContent=label("Close","닫기");
    find.placeholder=label("Find by name or path","이름 또는 경로로 검색");
    find.setAttribute("aria-label",find.placeholder);list.setAttribute("aria-label",label("Project list","프로젝트 목록"));
    if(drawer.open)drawProjects();
    renderChatFolderBar();
    newProjectBtn.textContent = label("+ New project", "+ 새 프로젝트");
    newProjectBtn.title = label("Create a new local project (Ctrl+Shift+N)", "새 로컬 프로젝트 만들기 (Ctrl+Shift+N)");
    newProjectDrawerBtn.textContent = label("+ New project", "+ 새 프로젝트");
    addTaskQuickBtn.title = label("Create a new task", "새 작업 만들기");
    addTaskQuickBtn.setAttribute("aria-label", addTaskQuickBtn.title);
    copyThreadBtn.textContent = label("Copy MD", "대화 복사");
    copyThreadBtn.title = label("Copy full conversation as Markdown", "현재 대화 전체를 Markdown으로 복사");
    folder.textContent = label("Open folder…", "폴더 열기…");
    toggle.textContent = label("Terminal", "터미널");
    panel.setAttribute("aria-label", toggle.textContent);
    const dark = document.documentElement.dataset.theme === "dark";
    themeBtn.textContent = dark ? label("Light", "라이트") : label("Dark", "다크");
    themeBtn.title = dark ? label("Switch to Light theme", "라이트 테마로 전환") : label("Switch to Ledger Dark theme", "Ledger 다크 테마로 전환");
    sidebarBtn.textContent = "☰";
    sidebarBtn.title = label("Toggle sidebar (Ctrl+B)", "사이드바 토글 (Ctrl+B)");
    sidebarBtn.setAttribute("aria-label", sidebarBtn.title);
    skillsBtn.textContent = label("Skills", "스킬");
    skillsBtn.title = label("Skills Registry (Ctrl+Shift+S)", "스킬 레지스트리 (Ctrl+Shift+S)");
    settingsBtn.textContent = label("⚙ Settings", "⚙ 설정");
    settingsBtn.title = label("Settings & Group Manager (Ctrl+,)", "설정 · 프로젝트/대화 그룹 관리 (Ctrl+,)");
    bellBtn.title = label("Notifications Center", "알림 센터");
    bellBtn.setAttribute("aria-label", bellBtn.title);
    if (!notifPanel.hidden) renderNotifPanel();
    paletteBtn.textContent = label("Search","검색");
    paletteBtn.title = label("Search chats and commands (Ctrl+K)","대화·명령 검색 (Ctrl+K)");
    toolsButton.textContent=label("Tools","도구");toolsButton.title=label("Project tools and settings","프로젝트 도구와 설정");
    toolbar.setAttribute("aria-label",toolsButton.title);
    renderStatusShortcuts();
    const row = groups.find(group => group.key === current?.key);
    if (row) {
      info.textContent=label(row.messages+" messages · "+row.tasks+" tasks","메시지 "+row.messages+" · 작업 "+row.tasks);
      if (!current.folder) info.textContent += label(" · History only", " · 기록 보기");
    }
  }
  async function catalog() {
    const sequence=++catalogRequest;
    const snapshot=await api.projects();if(sequence!==catalogRequest)return;
    groups = snapshot.groups; current = snapshot.current;
    if (snapshot.defaultParent) defaultParent = snapshot.defaultParent;
    const byName = new Map();
    for (const g of groups) {
      const name = g.name.toLowerCase();
      if (!byName.has(name)) byName.set(name, []);
      byName.get(name).push(g.key.split(/[\\/]/));
    }
    names = new Map();
    for(const g of groups) {
      const peers = byName.get(g.name.toLowerCase());
      const segments = g.key.split(/[\\/]/);
      let count = 1;
      while (count < segments.length && peers.filter(p => p.slice(-count).join("/") === segments.slice(-count).join("/")).length > 1)
        count++;
      names.set(g.key,count===1 ? g.name : segments.slice(-count).join("/"));
    }
    const active=groups.find(g=>g.key===current.key);
    toggle.disabled = !current.folder;
    labels(); updateMessageProjects();
    document.dispatchEvent(new CustomEvent("studio-catalog",{detail:active || {}}));
  }
  const alternatives = node("div","studio-message-projects");
  el("messages").after(alternatives);
  function updateMessageProjects() {
    const active = groups.find(g => g.key === current?.key);
    const others = groups.filter(g => g.messages > 0 && g.key !== current?.key);
    alternatives.hidden = !current || Boolean(active?.messages) || !others.length;
    if (alternatives.hidden) return;
    alternatives.replaceChildren(node("p","",label("Projects with messages","대화가 있는 프로젝트")),
      ...others.slice(0,5).map(g => {
        const link = node("button","qa-button",names.get(g.key)+" · "+g.messages);
        link.type = "button"; link.title = g.key; link.onclick = () => switchTo(g.key);
        return link;
      }));
  }
  async function switchTo(key, root) {
    try { await api.select(key, root); }
    catch (err) { await catalog(); error(err); }
  }
  // Refresh the options when the user returns from work in another app (throttled).
  let lastFocusRefresh = 0;
  window.addEventListener("focus", () => {
    const now = Date.now();
    if (now - lastFocusRefresh < 3000) return;
    lastFocusRefresh = now;
    catalog().catch(error);
  });
  let countSignature;
  document.addEventListener("memdex-state", () => {
    if(!current?.key && data.project)projectName.textContent=data.project;
    const signature = JSON.stringify([data.tasks.length,data.messages[0]?.id,data.messages.length,data.more]);
    if (signature !== countSignature) {
      countSignature = signature;
      catalog().catch(error);
    }
  });
  document.addEventListener("studio-chat-refresh", () => catalog().catch(error));
  folder.onclick = () => api.pickFolder().catch(error);
  function dimensions() {
    fit.fit();
    return [Math.max(2, term.cols), Math.max(1, term.rows)];
  }
  async function poll(version) {
    if (!attached || generation !== version) return;
    try {
      const result = await api.pollTerminal(cursor);
      if (generation !== version) return;
      cursor = result.cursor;
      if (result.data) term.write(result.data);
      if (result.exited) {
        attached = false;
        notice.textContent = label("Shell exited. Reopen Terminal to start again.", "셸이 종료됐어. 터미널을 다시 열면 시작해.");
      }
    } catch (err) { attached = false; error(err); }
    if (attached && !panel.hidden) timer = setTimeout(() => poll(version), 90);
  }
  toggle.onclick = async () => {
    if (busy) return;
    busy = true;
    const version = ++generation;
    try {
      if (!panel.hidden) {
        clearTimeout(timer); panel.hidden = true;
        toggle.setAttribute("aria-expanded", "false"); return;
      }
      panel.hidden = false;
      toggle.setAttribute("aria-expanded", "true");
      if (!term) {
        await document.fonts.load('14px "IBM Plex Mono"');
        const dark = document.documentElement.dataset.theme === "dark";
        term = new Terminal({ cursorBlink: !matchMedia("(prefers-reduced-motion: reduce)").matches,
          screenReaderMode: true, scrollback: 2000, fontFamily: '"IBM Plex Mono", "Pretendard", monospace', fontSize: 14,
          theme: dark
            ? { background: "#0e1a1c", foreground: "#ece5d6", cursor: "#f0b03f" }
            : { background: "#192436", foreground: "#f1f4fb", cursor: "#f3bc60" } });
        fit = new FitAddon.FitAddon(); term.loadAddon(fit); term.open(host);
        term.onData(data => { if (attached) api.typeTerminal(data).catch(error); });
        new ResizeObserver(() => {
          if (attached && !panel.hidden) api.resizeTerminal(...dimensions()).catch(error);
        }).observe(host);
      }
      const { created } = await api.openTerminal(...dimensions());
      if (!attached || created) { cursor = 0; term.reset(); }
      attached = true; notice.textContent = ""; term.focus(); await poll(version);
    } catch (err) { error(err); panel.hidden = true; toggle.setAttribute("aria-expanded", "false"); }
    finally { busy = false; }
  };
  if (new URL(location.href).searchParams.has("history")) document.body.classList.add("studio-history");
  el("language").addEventListener("click", () => { labels(); updateMessageProjects(); });
  labels(); catalog().catch(error);
})();
