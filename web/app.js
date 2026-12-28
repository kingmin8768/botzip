"use strict";

(() => {
  const {t:ui, english} = window.BotzipLocale;
  const $ = id => document.getElementById(id);
  const input = $("body"), form = $("composer"), feedback = $("feedback");
  const {avatar, glyph, codeBot} = window.BotzipUI;
  const builtins = ["폴더봇", codeBot];
  const main = "메인";
  const examples = {
    "메인": "이 방의 작업 목표를 보고 팀원들에게 일을 분담한 뒤 결과를 정리해 줘.",
    "폴더봇": "최상위 폴더 목록을 보여줘.",
    [codeBot]: "현재 프로젝트의 바로 아래 폴더를 확인하고 구조를 짧게 설명해 줘."
  };
  const statusLabels = {pending:"대기 중", running:"진행 중", done:"완료", error:"오류", skipped:"건너뜀"};
  const search = new URLSearchParams(location.search);
  let returnMention = search.get("mention");
  let roomId = search.has("room") ? Number(search.get("room")) : null;
  const requestedProject = Number(search.get("project"));
  let graphView = search.get("tab") === "graph";
  let workspace, project, channel, room, editing, saving = false;
  let parentId = null, factId = null, busy = false, retry = null;
  let targets = [];
  const sampleTools = ["할 일 정리", "링크 모음"];
  const sampleNote = "토요일 독서 모임 준비\n- [x] 장소 예약\n- [ ] 다음 책 투표 열기\n- [ ] 참석자에게 일정 보내기\n읽을거리 https://example.org/books";
  let revision = 0, workspaceRevision = 0, turnsKey, factsKey, chatDirty = true, graphDirty = true;
  let workspaceDue = 0, roomTag = null;
  const turnKeys = new Map();

  function roleOf(member) {
    if (english() && member) {
      if (member.name === codeBot) return "Use your local Codex CLI for programming and code review.";
      if (member.name === "폴더봇") return "List top-level folders in this project.";
      if (member.kind === "local") return {
        "할 일 정리":"Collect open checkboxes and TODO items.",
        "링크 모음":"List unique web addresses in order of appearance.",
        "글자 통계":"Count characters, words and lines."
      }[member.name];
    }
    return member?.role;
  }

  function recipient(name) {
    return name.includes(" ") ? ui(name) : name;
  }

  function element(tag, text, className) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function button(label, click, className) {
    const el = element("button", label, className);
    el.type = "button";
    el.onclick = click;
    return el;
  }

  function roomURL(id, graph = graphView, turn = null) {
    const url = new URL("/", location.origin);
    if (id != null) url.searchParams.set("room", id);
    if (graph) url.searchParams.set("tab", "graph");
    if (turn != null) url.hash = "turn-" + turn;
    return url.pathname + url.search + url.hash;
  }

  async function api(url, payload) {
    const res = await fetch(url, payload === undefined ? {} : {
      method:"POST", headers:{"Content-Type":"application/json","X-Botzip":"1"},
      body:JSON.stringify(payload)
    });
    return readJSON(res);
  }

  async function readJSON(res) {
    if (!res.ok) {
      const error = await res.json().catch(() => ({}));
      throw Error(error.error || ui("요청을 처리하지 못했습니다. (") + res.status + ")");
    }
    return res.json();
  }

  function connection(message = "") {
    if ($("connection").textContent !== message) $("connection").textContent = message;
    if ($("connection").hidden !== !message) $("connection").hidden = !message;
  }

  function invited() {
    return channel?.members ?? builtins;
  }

  function available(name) {
    return (name === main && !channel?.direct) || (invited().includes(name) &&
      (builtins.includes(name) || workspace?.team.some(member => member.name === name)));
  }

  function automatic(name) {
    if (name === codeBot && !room?.codex) return false;
    const member = workspace?.team.find(m => m.name === name);
    return available(name) && member?.kind !== "manual" &&
      (member?.kind !== "paired" || member.relay_projects?.includes(project?.id));
  }

  function acceptsFact(name) {
    if (name === main) return invited().some(automatic);
    if (!available(name)) return false;
    if (name === codeBot) return true;
    const member = workspace.team.find(m => m.name === name);
    if (member?.kind === "device") return member.action === "codex";
    return ["http", "openai", "codex", "subscription", "mcp", "paired"].includes(member?.kind);
  }

  function listURL(id) {
    return id == null ? "/" : "/?project=" + encodeURIComponent(id);
  }

  function chatRow({record, name, members, subtitle, group = false}) {
    const row = record ? element("a", undefined, "chat-row") :
      button(undefined, () => openDirect(name, row), "chat-row");
    row.dataset.thread = record ? "room-" + record.id : "bot-" + name;
    if (record) {
      row.href = roomURL(record.id, false);
      if (record.id === roomId) {
        row.setAttribute("aria-current", "page");
      }
    }
    const details = element("span", undefined, "row-details");
    const heading = element("span", undefined, "row-heading");
    heading.append(element("strong", name));
    const preview = record?.preview;
    if (preview) {
      const date = new Date(preview.created * 1000);
      const now = new Date();
      const format = date.toDateString() === now.toDateString() ?
        {hour:"numeric", minute:"2-digit"} : {month:"numeric", day:"numeric"};
      if (date.getFullYear() !== now.getFullYear()) format.year = "numeric";
      const time = element("time", date.toLocaleString(document.documentElement.lang, format));
      time.dateTime = date.toISOString();
      heading.append(time);
    }
    let previewText = subtitle;
    if (preview?.author === "함께 묻기") {
      previewText = english() ? "Ask together · Compare replies" : preview.text;
    } else if (preview) {
      const mine = preview.author === "나";
      const text = mine || preview.author === "폴더봇" ? preview.text : replyText(preview.text).textContent;
      previewText = (mine ? ui("나") : preview.author) + " · " + text;
    }
    details.append(heading, element("span", previewText, "row-preview"));
    row.append(avatar(members, group), details);
    return row;
  }

  async function openDirect(name, row) {
    row.disabled = true;
    $("list-status").hidden = true;
    try {
      const result = await api("/api/direct", {project:project.id, name});
      location.assign(roomURL(result.id, false));
    } catch (err) {
      listStatus(err.message);
      row.disabled = false;
      row.focus();
    }
  }

  function listStatus(message = "") {
    $("list-status").textContent = message;
    $("list-status").hidden = !message;
  }

  function renderChatList() {
    const query = $("chat-search").value.trim().normalize("NFC").toLocaleLowerCase("ko-KR");
    const matches = (...terms) => terms.join(" ").toLocaleLowerCase("ko-KR").includes(query);
    const latest = item => item?.preview?.created ?? -1;
    const rooms = project?.rooms ?? [];
    const active = document.activeElement?.dataset.thread;
    const groups = rooms.filter(r => !r.direct && matches(r.name, ...r.members))
      .sort((a, b) => latest(b) - latest(a))
      .map(r => chatRow({record:r, name:r.name, members:r.members, group:true,
        subtitle:r.members.length ? r.members.join(", ") : ui("참여 봇 없음")}));
    const directByBot = new Map(rooms.filter(r => r.direct).map(r => [r.direct, r]));
    const bots = new Map((workspace?.team ?? []).filter(m => m.name !== main).map(m => [m.name, roleOf(m)]));
    for (const name of directByBot.keys()) if (!bots.has(name)) bots.set(name, ui("연결 확인 필요"));
    const direct = [...bots].filter(([name, role]) => matches(name, role))
      .sort(([a], [b]) => latest(directByBot.get(b)) - latest(directByBot.get(a)))
      .map(([name, role]) => chatRow({record:directByBot.get(name), name, members:[name], subtitle:role}));
    $("group-rooms").replaceChildren(...(groups.length ? groups :
      [element("p", query ? ui("검색 결과 없음") : ui("단체방이 없습니다."), "list-empty")]));
    $("direct-rooms").replaceChildren(...(direct.length ? direct :
      [element("p", query ? ui("검색 결과 없음") : ui("연결 관리에서 봇을 추가하세요."), "list-empty")]));
    if (active) {
      [...groups, ...direct].find(row => row.dataset.thread === active)?.focus({preventScroll:true});
    }
  }

  if (navigator.platform.includes("Mac")) document.querySelector(".chat-search kbd").textContent = "⌘ K";
  $("chat-search").oninput = renderChatList;
  $("language").onclick = () => {
    window.BotzipLocale.toggle();
    feedback.textContent = "";
    graphDirty = true;
    if (workspace) renderWorkspace();
  };
  const togglePanel = $("toggle-panel");
  togglePanel.onclick = () => {
    const closed = document.body.classList.toggle("collapsed");
    togglePanel.setAttribute("aria-expanded", String(!closed));
    togglePanel.title = closed ? ui("채팅 목록 펼치기") : ui("채팅 목록 접기");
    togglePanel.setAttribute("aria-label", togglePanel.title);
  };
  document.addEventListener("keydown", event => {
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k" ||
        event.isComposing || document.querySelector("dialog[open]")) return;
    if (document.body.classList.contains("collapsed")) togglePanel.click();
    if (!$("chat-search").getClientRects().length) return;
    event.preventDefault();
    $("chat-search").focus();
    $("chat-search").select();
  });
  $("projects").onchange = event => location.assign(listURL(event.target.value));
  $("new-room").onclick = () => openSettings("room", project);
  $("edit-project").onclick = () => openSettings("project", project, project);

  function renderWorkspace() {
    const projects = workspace.projects;
    project = projects.find(p => p.rooms.some(r => r.id === roomId)) ??
      projects.find(p => p.id === requestedProject) ?? projects[0];
    if (roomId === null) roomId = project?.rooms.find(r => !r.direct)?.id ?? null;
    channel = project?.rooms.find(r => r.id === roomId);
    $("projects").replaceChildren(...projects.map(p => new Option(p.name, p.id, false, p === project)));
    $("projects").disabled = $("edit-project").disabled = $("new-room").disabled = !project;
    $("chat-list-link").href = listURL(project?.id);
    const direct = channel?.direct;
    $("project-name").textContent = project ? project.name + (direct ? ui(" · 개인톡") : ui(" · 팀원 ") + (channel?.members.length ?? 0) + ui("명")) : ui("작업실");
    $("room-name").textContent = channel?.name ?? ui("대화방 선택");
    $("room-avatar").replaceChildren(avatar(channel?.members ?? [], !direct));
    document.title = channel && document.body.dataset.view === "room" ? channel.name + ui(" · 봇집") : ui("봇집 · 채팅");
    if (!$("welcome-bot").firstChild) $("welcome-bot").append(avatar([direct || main]));
    $("welcome-title").textContent = direct ? direct + ui("에게 첫 메시지 보내기") : ui("어떤 일을 함께할까요?");
    $("welcome-focus").textContent = (direct && roleOf(workspace.team.find(m => m.name === direct))) ||
      channel?.focus || project?.focus ||
      ui("봇을 부르려면 @이름을 입력하세요. 그냥 보내면 이 방에 메모로 남아요.");
    $("edit-room").disabled = !channel;
    $("edit-room").hidden = Boolean(direct);
    $("mentions").hidden = Boolean(direct);
    $("try-compare").hidden = Boolean(direct);
    form.dataset.direct = String(Boolean(direct));
    for (const el of document.querySelectorAll("[data-start]")) el.hidden = !available(el.dataset.start);
    renderChatList();
    if ($("team-dialog").open) renderTeam();
    chatDirty = true;
    syncView();
    controls();
  }

  async function loadWorkspace() {
    const request = ++workspaceRevision;
    const data = await api("/api/workspace");
    if (request !== workspaceRevision) return;
    workspaceDue = Date.now() + 7500;
    if ($("list-status").dataset.networkError) {
      listStatus();
      delete $("list-status").dataset.networkError;
    }
    if (JSON.stringify(data) === JSON.stringify(workspace)) return;
    workspace = data;
    renderWorkspace();
  }

  document.addEventListener("visibilitychange", () => {
    if (workspace && !document.hidden) loadWorkspace().catch(workspaceError);
  });

  function workspaceError() {
    $("list-status").dataset.networkError = "true";
    listStatus(ui("채팅 목록을 불러올 수 없습니다. 다시 연결하는 중입니다."));
  }

  function teamMembers() {
    const members = [{name:main, role:ui("초대한 팀원에게 일을 분담하고 결과를 정리합니다.")}];
    for (const name of invited()) {
      if (name === main || !available(name) || (factId !== null && !acceptsFact(name))) continue;
      const member = workspace.team.find(m => m.name === name);
      members.push(member ?? {name, role:name === "폴더봇" ? ui("로컬 폴더 조회") : "Codex CLI"});
    }
    return members;
  }

  function renderTeam() {
    $("team").replaceChildren(...teamMembers().map(member => {
      const el = button(undefined, () => {
        $("team-dialog").close();
        mention(member.name);
      }, "team-member");
      el.append(avatar([member.name]), element("strong", "@" + member.name), element("span", roleOf(member)));
      if (member.kind === "paired") el.append(element("small",
        automatic(member.name) ? ui("내장 워커 실행 중 · @메인 배정 가능") :
          member.status === "paired" ? ui("수신함 연결됨 · @메인 배정 꺼짐") : ui("외부 앱 연결 대기")));
      if (member.kind === "manual") el.append(element("small", ui("사용자 전달 · 직접 호출")));
      if (member.kind === "mcp") el.append(element("small", ui("MCP 도구 자동 호출")));
      if (member.name === codeBot) el.append(element("small", "", "cli-state"));
      return el;
    }));
    cliState();
  }

  function cliState() {
    const el = $("team").querySelector(".cli-state");
    if (el && room) el.textContent = room.codex ? ui("Codex CLI 감지됨") : ui("CLI 설치 필요");
  }

  $("pick-team").onclick = () => {
    renderTeam();
    $("team-dialog").showModal();
  };

  function compareNotice(names) {
    const picked = names.map(name => room.compare.find(option => option.name === name));
    if (picked.some(item => !item)) return ui("사용할 수 없는 봇이 있어요. 대상을 다시 선택하세요.");
    if (picked.every(item => item.kind === "local")) return ui("이 PC에서만 처리해요. 로그인이나 외부 전송이 없어요.");
    let message = ui("선택한 봇에 메시지를 전송해요. 서비스 이용료가 발생할 수 있어요.");
    if (picked.some(item => ["codex", "subscription"].includes(item.kind))) message += ui(" CLI는 프로젝트 폴더를 읽을 수 있어요.");
    return message;
  }

  function startCompare(names, text = "") {
    if (busy || !room || channel.direct || factId !== null || parentId !== null) return;
    targets = names;
    if (!input.value.trim()) input.value = text;
    feedback.textContent = text && input.value !== text ? ui("작성 중인 메시지를 유지했어요.") : "";
    controls();
    input.focus();
  }

  $("try-compare").prepend(avatar(sampleTools, true));
  $("try-compare").onclick = () => startCompare(sampleTools, ui(sampleNote));
  $("pick-compare").onclick = () => {
    const options = $("compare-options");
    const dialog = $("compare-dialog");
    const selected = new Set(targets.filter(name => room.compare.some(m => m.name === name)));
    const kinds = {http:"HTTP", codex:"Codex CLI", subscription:ui("구독 CLI"), openai:ui("모델 API"), mcp:"MCP"};
    options.replaceChildren();
    function update() {
      const count = selected.size;
      $("use-compare").disabled = count < 2 || count > 4;
      $("use-compare").textContent = count + ui("개 선택 완료");
      $("compare-notice").textContent = count ? compareNotice([...selected]) : ui("선택 후 메시지를 작성하고 전송하세요.");
      for (const check of options.querySelectorAll("input")) check.disabled = !check.checked && count >= 4;
    }
    for (const local of [true, false]) {
      options.append(element("h3", local ? ui("이 PC의 도구") : ui("이 방에 초대한 봇")));
      const group = room.compare.filter(item => (item.kind === "local") === local);
      if (!group.length) {
        const link = element("a", ui("연결 관리에서 자동 응답 봇 추가하기"), "team-connect");
        link.href = $("setup-link").href;
        options.append(link);
      }
      for (const item of group) {
        const label = element("label");
        const check = element("input");
        check.type = "checkbox";
        check.checked = selected.has(item.name);
        check.onchange = () => {
          if (check.checked) selected.add(item.name);
          else selected.delete(item.name);
          update();
        };
        const title = element("strong", recipient(item.name));
        if (!local) title.append(element("small", kinds[item.kind]));
        const info = element("span");
        info.append(title, element("span", roleOf(item)));
        label.append(avatar([item.name]), info, check);
        options.append(label);
      }
    }
    $("use-compare").onclick = () => {
      dialog.close();
      startCompare([...selected]);
    };
    update();
    dialog.showModal();
  };
  for (const btn of document.querySelectorAll("[data-close]")) {
    btn.onclick = () => btn.closest("dialog").close();
  }

  function openSettings(kind, owner, record) {
    editing = {kind, owner, record};
    const isProject = kind === "project";
    $("settings-title").textContent = english() ?
      (isProject ? record ? "Project settings" : "New project" : record ? "Room settings" : "New room") :
      (isProject ? "프로젝트" : "대화방") + (record ? " 설정" : " 만들기");
    $("setting-name").value = record?.name ?? "";
    $("setting-focus").value = record?.focus ?? "";
    $("project-fields").hidden = !isProject;
    $("default-members").hidden = !isProject || !!record;
    $("room-fields").hidden = isProject;
    $("primary").required = isProject;
    $("primary").value = isProject ? record?.primary ?? "" : "";
    for (const key of ["trusted", "reference"]) $(key).value = (record?.[key] ?? []).join("\n");
    if (!isProject) {
      const selected = record?.members ?? builtins;
      const names = new Set([...workspace.team.map(m => m.name), ...builtins, ...selected]);
      names.delete(main);
      $("member-options").replaceChildren(...Array.from(names, name => {
        const label = element("label", undefined, "member-option");
        const checkbox = element("input");
        checkbox.type = "checkbox";
        checkbox.value = name;
        checkbox.checked = selected.includes(name);
        const member = workspace.team.find(m => m.name === name);
        const role = roleOf(member) || (builtins.includes(name) ? "" : ui("현재 연결 설정 없음"));
        label.append(checkbox, element("span", "@" + name + (role ? " · " + role : "")));
        return label;
      }));
    }
    $("settings-error").textContent = "";
    $("settings").showModal();
    $("setting-name").focus();
  }
  $("new-project").onclick = () => openSettings("project");
  $("edit-room").onclick = () => openSettings("room", project, channel);
  $("settings").addEventListener("cancel", event => { if (saving) event.preventDefault(); });

  $("settings-form").onsubmit = async event => {
    event.preventDefault();
    if (saving) return;
    const {kind, owner, record} = editing;
    const isProject = kind === "project";
    const payload = {name:$("setting-name").value.trim(), focus:$("setting-focus").value.trim()};
    if (record) payload.id = record.id;
    if (isProject) {
      payload.primary = $("primary").value.trim();
      for (const key of ["trusted", "reference"]) {
        payload[key] = $(key).value.split("\n").map(s => s.trim()).filter(Boolean);
      }
    } else {
      payload.project = owner.id;
      payload.members = Array.from($("member-options").querySelectorAll(":checked"), el => el.value);
    }
    saving = true;
    $("settings-error").textContent = "";
    const buttons = $("settings-form").querySelectorAll("button");
    buttons.forEach(el => { el.disabled = true; });
    try {
      const result = await api(isProject ? "/api/projects" : "/api/rooms", payload);
      $("settings").close();
      const target = isProject ? (record && owner.id === project?.id ? roomId : result.room) : result.id;
      if (target !== roomId) location.assign(roomURL(target));
      else {
        await loadWorkspace();
        feedback.textContent = ui("설정을 저장했습니다.");
      }
    } catch (err) {
      if ($("settings").open) $("settings-error").textContent = err.message;
      else connection(ui("설정을 저장했습니다. 목록을 다시 불러오려면 새로고침하세요."));
    } finally {
      saving = false;
      buttons.forEach(el => { el.disabled = false; });
    }
  };

  function factText(fact) {
    return [fact.subject, fact.relation, fact.object].join(" · ");
  }

  function controls() {
    const text = input.value.trimStart();
    const direct = channel?.direct;
    const comparing = targets.length > 0;
    const incomplete = !direct && !comparing && /^@\S*$/.test(text.trimEnd());
    const name = comparing ? null : direct || text.match(/^@(\S+)/)?.[1];
    const invalid = name && !available(name);
    const needsCLI = room && !room.codex && (name === codeBot || (name === main && room.mainNeedsCodex));
    const missingTarget = comparing && targets.some(n => !room.compare.some(opt => opt.name === n));
    const emptyTeam = name === main && !invited().some(automatic);
    if (name !== codeBot || !available(name)) parentId = null;
    if (!direct && !text.startsWith("@")) factId = null;
    const cannotUsePin = factId !== null && !acceptsFact(name);
    let notice = "";
    if (comparing) notice = compareNotice(targets);
    else if (invalid) notice = direct ? ui("연결 관리에서 이 봇의 연결을 확인하세요.") :
      ui("이 방에서 부를 수 없는 팀원입니다. 대화방 설정에서 초대 및 연결 상태를 확인하세요.");
    else if (emptyTeam) notice = ui("배정 가능한 팀원이 없습니다. 연결 관리에서 외부 에이전트의 @메인 배정을 켜거나 자동 호출 봇을 초대하세요.");
    else if (cannotUsePin) notice = ui("이 대상에게 지식을 전달할 수 없습니다. 팀원 선택에서 다른 대상을 고르거나 첨부를 해제하세요.");
    else if (name === main) notice = ui("메인과 담당 봇에 요청, 프로젝트·방 정보, 폴더명과 관련 지식을 보냅니다. 담당 봇에 따라 최근 대화 최대 3건도 포함될 수 있습니다. 배정 가능 · ") + invited().filter(automatic).join(", ");
    else if (direct && !text) notice = "";
    else if (name === codeBot) notice = ui("질문, 프로젝트·폴더 정보, 관련 지식과 첨부한 답변을 내 Codex 계정으로 보냅니다.") + (direct ? ui(" 이 개인톡의 최근 대화 최대 3건도 포함됩니다.") : "");
    else if (name === "폴더봇" || workspace?.team.some(m => m.name === name && m.kind === "folder")) notice = "@" + name + ui("이 이 PC에서 프로젝트의 폴더 목록을 조회합니다.");
    else if (name) {
      const member = workspace.team.find(m => m.name === name);
      const route = {device:ui("기기로"), http:ui("외부 서비스로"), mcp:ui("MCP 도구로"), openai:ui("모델로"), codex:ui("Codex 계정으로"), subscription:ui("로컬 CLI로")};
      if (member?.kind === "manual") {
        notice = ui("요청을 원래 대화에 복사하고 받은 답변을 이 방에 붙여 넣으세요.");
      } else if (member?.kind === "paired") {
        notice = ui("요청을 외부 앱 수신함에 보냅니다. 연결된 앱이나 워커가 답을 보내면 이 대화에 표시합니다.");
      } else if (member?.kind === "device" && member.action !== "codex") {
        notice = "@" + name + ui("에 연결된 기기로 작업 요청을 보냅니다. 폴더 조회는 등록된 프로젝트에서 실행하며, Codex 작업에는 질문과 관련 지식도 전달합니다.");
      } else {
        notice = ui("요청, 프로젝트·대화방 정보, 폴더 이름과 관련 지식을 @") + name + ui("에 연결된 ") + (route[member?.kind] || ui("봇으로")) + ui(" 직접 보냅니다.");
        if (direct || member?.status) notice += ui(" 이 방에서 해당 봇과 나눈 최근 대화 최대 3건도 포함됩니다.");
      }
    }
    const fact = factId === null ? null : room?.facts.find(f => f.id === factId);
    if (needsCLI) notice = (name === main ? ui("메인에 사용할 모델을 연결하거나 Codex CLI를 설치하세요. ") :
      ui("코드봇을 쓰려면 Codex CLI 설치와 로그인 후 봇집을 다시 시작하세요. ")) + notice;
    $("setup-link").hidden = !needsCLI || !suggestions.hidden;
    $("forward").hidden = !comparing && parentId === null && !fact;
    $("forward-label").textContent = comparing ? targets.map(recipient).join(" · ") : fact ? ui("지식 #") + fact.id + " · " + factText(fact) :
      parentId === null ? "" : ui("답변 #") + parentId + ui(" 전달");
    $("cancel").textContent = comparing ? ui("함께 묻기 해제") : ui("첨부 해제");
    $("pick-compare").querySelector("span").textContent = comparing ? ui("대상 변경") : ui("함께 묻기");
    $("pick-team").hidden = document.querySelector("[data-mention]").hidden = comparing;
    input.placeholder = comparing ? ui("선택한 대상에게 보낼 메시지") :
      direct ? direct + ui("에게 메시지 보내기") : ui("메모를 쓰거나 @이름으로 팀원을 불러 보세요");
    $("codex-note").textContent = notice;
    $("codex-note").hidden = !notice || !suggestions.hidden;
    const locked = busy || !room || !channel;
    $("send").disabled = locked || !text || incomplete || Boolean(invalid) || emptyTeam || cannotUsePin || needsCLI || missingTarget;
    input.readOnly = locked;
    for (const el of document.querySelectorAll("[data-start], [data-mention], #pick-team, .handoff, #cancel")) {
      el.disabled = locked;
    }
    $("try-compare").disabled = $("pick-compare").disabled = locked || parentId !== null || factId !== null;
  }

  function draft(name, message, parent = null, fact = null) {
    if (busy || !room) return;
    targets = [];
    changeView(false);
    parentId = parent;
    factId = fact;
    input.value = channel?.direct ? message : "@" + name + " " + message;
    feedback.textContent = "";
    controls();
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }

  function mention(name) {
    const message = input.value.trimStart().replace(/^@\S+\s*/, "");
    draft(name, message || (name === main ? ui(examples[main]) : ""), name === codeBot ? parentId : null, factId);
  }
  for (const btn of document.querySelectorAll("[data-start]")) {
    btn.prepend(avatar([btn.dataset.start]));
    btn.onclick = () => draft(btn.dataset.start, ui(examples[btn.dataset.start]));
  }
  for (const btn of document.querySelectorAll("[data-mention]")) btn.onclick = () => mention(btn.dataset.mention);
  $("cancel").onclick = () => {
    targets = [];
    parentId = factId = null;
    controls();
    input.focus();
  };
  const suggestions = $("mention-list");
  const aliases = new Map([[main, "main lead"], ["폴더봇", "folder"], [codeBot, "code codex"]]);

  function hideSuggestions() {
    suggestions.hidden = true;
    input.removeAttribute("aria-activedescendant");
  }

  function highlight(option) {
    suggestions.querySelector('[aria-selected="true"]')?.setAttribute("aria-selected", "false");
    option.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({block:"nearest"});
  }

  function suggest() {
    hideSuggestions();
    const prefix = input.value.trimStart().match(/^@(\S*)$/);
    if (!prefix || channel?.direct || targets.length || !room || busy) return;
    const query = prefix[1].toLowerCase();
    const matches = teamMembers().filter(({name}) => name.toLowerCase().includes(query) ||
      aliases.get(name)?.includes(query));
    if (!matches.length) return;
    suggestions.replaceChildren(...matches.map((member, i) => {
      const option = button(undefined, () => {
        hideSuggestions();
        draft(member.name, "", member.name === codeBot ? parentId : null, factId);
      });
      option.id = "mention-" + i;
      option.tabIndex = -1;
      option.setAttribute("role", "option");
      option.onpointerdown = event => event.preventDefault();
      option.append(avatar([member.name]), element("strong", "@" + member.name), element("span", roleOf(member)));
      return option;
    }));
    suggestions.hidden = false;
    highlight(suggestions.children[matches.findIndex(m => m.name === prefix[1])] ?? suggestions.firstElementChild);
  }

  input.addEventListener("blur", hideSuggestions);
  input.addEventListener("input", () => {
    suggest();
    controls();
  });
  input.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229 || event.shiftKey) return;
    if (!suggestions.hidden && ["ArrowUp", "ArrowDown", "Enter", "Escape"].includes(event.key)) {
      event.preventDefault();
      const active = $(input.getAttribute("aria-activedescendant"));
      if (event.key === "ArrowDown") highlight(active.nextElementSibling || suggestions.firstElementChild);
      else if (event.key === "ArrowUp") highlight(active.previousElementSibling || suggestions.lastElementChild);
      else if (event.key === "Escape") { hideSuggestions(); controls(); }
      else active.click();
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      if (!$("send").disabled) form.requestSubmit();
    }
  });

  function sourceId() {
    return location.hash.match(/^#turn-(\d+)$/)?.[1];
  }

  function revealSource(id) {
    const el = $("turn-" + id);
    if (!el) {
      if (room) feedback.textContent = ui("이 방에서 원본 메시지를 찾을 수 없습니다.");
      return;
    }
    el.focus({preventScroll:true});
    el.scrollIntoView({block:"start"});
  }

  function changeView(graph, turn = null) {
    const url = roomURL(roomId, graph, turn);
    if (url !== location.pathname + location.search + location.hash) history.pushState(null, "", url);
    graphView = graph;
    syncView();
    if (turn != null) revealSource(turn);
  }

  function normalClick(event) {
    return event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
  }

  for (const id of ["chat-link", "graph-link"]) {
    $(id).onclick = event => {
      if (!normalClick(event)) return;
      event.preventDefault();
      changeView(id === "graph-link");
    };
  }
  window.addEventListener("popstate", () => {
    graphView = new URLSearchParams(location.search).get("tab") === "graph";
    syncView();
    if (!graphView && sourceId()) revealSource(sourceId());
  });

  function askFact(selected) {
    if (busy || !room) {
      changeView(false);
      feedback.textContent = ui("메시지 전송이 끝난 뒤 다시 질문하세요.");
      return;
    }
    const fact = room.facts.find(f => f.id === selected.id);
    if (!fact) {
      changeView(false);
      feedback.textContent = ui("선택한 지식이 더 이상 이 방에 없습니다.");
      return;
    }
    const target = [codeBot, ...invited(), main].find(acceptsFact);
    if (!target) {
      changeView(false);
      feedback.textContent = ui("지식에 관해 질문하려면 대화방 설정에서 연결된 팀원을 먼저 초대하세요.");
      (channel?.direct ? input : $("edit-room")).focus();
      return;
    }
    const message = channel?.direct ? input.value.trimStart() : input.value.trimStart().replace(/^@\S+\s*/, "");
    draft(target, message || ui("이 지식의 근거와 의미를 설명해 줘."), null, fact.id);
  }

  function syncView() {
    const params = new URLSearchParams(location.search);
    const view = params.has("room") || graphView || sourceId() ? "room" : "list";
    if (document.body.dataset.view !== view) {
      document.body.dataset.view = view;
      if (workspace) renderChatList();
    }
    $("chat").hidden = graphView;
    $("knowledge").hidden = !graphView;
    const connectRoom = channel?.direct ? project.rooms.find(r => !r.direct)?.id : roomId;
    for (const link of document.querySelectorAll("[data-connect]")) {
      if (connectRoom != null) link.href = "/connect?room=" + encodeURIComponent(connectRoom);
      else link.removeAttribute("href");
    }
    for (const [id, graph] of [["chat-link", false], ["graph-link", true]]) {
      $(id).href = roomURL(roomId, graph);
      if (graph === graphView) $(id).setAttribute("aria-current", "page");
      else $(id).removeAttribute("aria-current");
    }
    if (!room) return;
    if (!graphView && chatDirty) renderChat();
    if (graphView && graphDirty) {
      if (window.BotzipGraph) {
        window.BotzipGraph.render($("knowledge"), {room:roomId, facts:room.facts, turns:room.turns,
          onSource:id => changeView(false, id), onAsk:askFact, onChange:graphChanged});
      } else {
        $("knowledge").textContent = ui("지식 그래프를 불러올 수 없습니다. 페이지를 새로고침하세요.");
      }
      graphDirty = false;
    }
  }

  function sourceLink(label, id) {
    const link = element("a", label, "source-link");
    link.href = roomURL(roomId, false, id);
    link.onclick = event => {
      if (normalClick(event)) { event.preventDefault(); changeView(false, id); }
    };
    return link;
  }

  function captureButton(turn, source) {
    const btn = button(undefined, () => {
      window.BotzipGraph.capture({room:roomId, turn, source, onChange:graphChanged});
    }, "text-action");
    btn.append(glyph("save"));
    btn.title = ui("지식으로 저장");
    btn.setAttribute("aria-label", (source === "body" ? ui("메시지") : ui("답변")) + " #" + turn.id + ui(" 지식으로 저장"));
    return btn;
  }

  function copyButton(text) {
    const btn = button(undefined, async () => {
      try {
        await navigator.clipboard.writeText(text);
        feedback.textContent = ui("답변을 복사했습니다.");
      } catch {
        feedback.textContent = ui("복사 권한이 없습니다. 답변을 선택해 직접 복사하세요.");
      }
    }, "text-action");
    btn.title = ui("답변 복사");
    btn.setAttribute("aria-label", btn.title);
    btn.append(glyph("copy"));
    return btn;
  }

  async function graphChanged() {
    try {
      await refreshRoom();
    } catch {
      connection(ui("저장한 지식을 다시 불러오는 중입니다."));
    }
  }

  function manualReply(turn, bubble) {
    const panel = element("form", undefined, "manual-reply");
    const service = turn.handoff.service || turn.bot;
    panel.append(element("p", service + ui("의 원래 대화에 위 요청을 붙여 넣고, 받은 답변을 여기에 옮기세요.")));
    const actions = element("div", undefined, "reply-actions");
    const message = element("span", "", "hint");
    message.setAttribute("role", "status");
    actions.append(button(ui("요청 복사"), async () => {
      try {
        await navigator.clipboard.writeText(turn.body);
        message.textContent = ui("요청을 복사했습니다.");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(bubble);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        message.textContent = ui("요청을 선택했습니다. 복사한 뒤 원래 대화에 붙여 넣으세요.");
      }
    }, "secondary"));
    if (URL.canParse(turn.handoff.url)) {
      const url = new URL(turn.handoff.url);
      if (url.protocol === "https:" && !url.username && !url.password) {
        const link = element("a", service + ui(" 대화 열기 ↗"), "source-link");
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        actions.append(link);
      }
    }
    const label = element("label", service + ui("에서 받은 답변"));
    const field = element("textarea");
    field.id = "manual-reply-" + turn.id;
    field.value = $(field.id)?.value || "";
    field.rows = 3;
    field.maxLength = 16000;
    field.required = true;
    label.htmlFor = field.id;
    const submit = element("button", ui("이 요청에 답변 저장"), "secondary");
    submit.type = "submit";
    panel.append(actions, label, field, submit, message);
    panel.onsubmit = async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const reply = field.value.trim();
      if (!reply) { field.focus(); return; }
      submit.disabled = field.readOnly = true;
      try {
        await api("/api/connections/reply", {room:roomId, turn:turn.id, reply});
        message.textContent = ui("답변을 저장했습니다. 대화 기록을 갱신합니다.");
      } catch (err) {
        message.textContent = err.message;
        submit.disabled = field.readOnly = false;
        return;
      }
      await refreshRoom().catch(() => connection(ui("저장한 답변을 다시 불러오는 중입니다.")));
    };
    return panel;
  }

  function saveComparison(turn) {
    // Indent untrusted messages as literal Markdown blocks, including embedded HTML and image URLs.
    const literal = text => text.replace(/^/gm, "    ");
    const sections = [ui("# 함께 묻기"), ui("## 메시지"), literal(turn.body)];
    for (const task of turn.tasks) {
      sections.push("## " + recipient(task.agent) + " · " + ui(statusLabels[task.status]), literal(task.result));
    }
    const link = element("a");
    link.href = URL.createObjectURL(new Blob([sections.join("\n\n") + "\n"], {type:"text/markdown;charset=utf-8"}));
    link.download = "botzip-" + turn.id + ".md";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  function replyText(text) {
    // Model output is untrusted. Only create text, emphasis and code nodes.
    const p = element("p");
    const tokens = /^```[^\n]*\n([\s\S]*?)^```[ \t]*$|`([^`\n]+)`|\*\*([^*\n]+)\*\*/gm;
    let start = 0;
    for (const match of text.matchAll(tokens)) {
      const [raw, block, code, bold] = match;
      p.append(text.slice(start, match.index), bold ? element("strong", bold) :
        element("code", code ?? block.replace(/\r?\n$/, ""), code ? "" : "code-block"));
      start = match.index + raw.length;
    }
    p.append(text.slice(start));
    return p;
  }

  function comparison(turn) {
    const results = element("section", undefined, "comparison");
    results.setAttribute("aria-label", ui("함께 묻기 결과"));
    const header = element("div", undefined, "result-head");
    const count = turn.tasks.filter(t => t.status === "done").length;
    const summary = english() ? "Ask together · " + count + "/" + turn.tasks.length : turn.reply;
    const status = element("strong", turn.status === "pending" ? ui("함께 묻는 중…") : summary);
    status.setAttribute("role", "status");
    header.append(glyph("compare"), status);
    if (turn.status !== "pending") {
      const again = button(ui("다시 묻기"), () => startCompare(turn.tasks.map(t => t.agent), turn.body), "text-action handoff");
      const save = button(ui("Markdown 저장"), () => saveComparison(turn), "text-action");
      save.title = ui("Markdown 저장");
      save.setAttribute("aria-label", save.title);
      save.replaceChildren(glyph("download"), element("span", save.title));
      header.append(again, save);
    }
    results.append(header);
    for (const task of turn.tasks) {
      const card = element("div", undefined, "answer");
      card.dataset.status = task.status;
      const title = element("div", undefined, "result-head");
      title.append(avatar([task.agent]), element("strong", recipient(task.agent)));
      if (task.status === "done") {
        const copy = copyButton(task.result);
        copy.setAttribute("aria-label", recipient(task.agent) + ui(" 답변 복사"));
        title.append(copy);
      } else {
        title.append(element("small", ui(statusLabels[task.status])));
      }
      card.append(title, task.status === "done" && !task.agent.includes(" ") ?
        replyText(task.result) : element("p", task.result || ui("답변을 기다리고 있어요.")));
      results.append(card);
    }
    return results;
  }

  function renderTurn(turn, delegated) {
    const box = element("article", undefined, "turn");
    box.id = "turn-" + turn.id;
    box.tabIndex = -1;
    box.setAttribute("aria-label", ui("메시지 #") + turn.id);
    const stamp = new Date(turn.created * 1000);
    const time = element("time", stamp.toLocaleString(document.documentElement.lang, {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit"}));
    time.dateTime = stamp.toISOString();
    const author = element("div", undefined, "author");
    author.append(time, element("strong", delegated ? ui("@메인 · 작업 배정") : ui("나")));
    const bubble = element("p", turn.body, "bubble");
    box.append(author, bubble);
    const actions = element("div", undefined, "user-actions");
    if (turn.parent) actions.append(sourceLink((delegated ? ui("@메인 요청 #") : ui("원래 답변 #")) + turn.parent + ui(" 보기"), turn.parent));
    if (turn.body && window.BotzipGraph) author.prepend(captureButton(turn, "body"));
    if (actions.childElementCount) box.append(actions);
    if (!turn.bot) return box;
    if (turn.compare) {
      box.append(comparison(turn));
      return box;
    }

    const isFolder = turn.bot === "폴더봇";
    const reply = element("div", undefined, "reply");
    const content = element("div");
    content.append(element("strong", turn.bot));
    if (turn.status === "waiting_user" && turn.handoff) {
      content.append(manualReply(turn, bubble));
    } else if (turn.status === "waiting_agent") {
      content.append(element("p", ui("외부 앱의 응답을 기다리는 중입니다.")));
    } else {
      if (turn.handoff && turn.handoff.kind !== "paired" && turn.status === "done") {
        content.append(element("span", ui("사용자 전달"), "step-status"));
      }
      const text = turn.status === "pending" ? ui("답변을 작성하고 있습니다…") : turn.summary ?? turn.reply;
      content.append(turn.status === "done" && !isFolder ? replyText(text) :
        element("p", text, turn.status === "error" ? "error" : ""));
    }
    if (turn.tasks?.length) {
      const steps = element("ol", undefined, "steps");
      steps.setAttribute("aria-label", ui("팀 작업 단계"));
      for (const task of turn.tasks) {
        const li = element("li");
        li.append(element("b", task.agent), element("span", ui(statusLabels[task.status]) || task.status, "step-status"),
          element("p", task.instruction));
        if (task.result) {
          const result = task.agent === "폴더봇" ? element("p", task.result) : replyText(task.result);
          result.className = "step-result";
          li.append(result);
        }
        steps.append(li);
      }
      content.append(steps);
    }
    if (turn.evidence?.length) {
      const list = element("ul", undefined, "citations");
      for (const fact of turn.evidence) {
        const item = element("li");
        item.append(sourceLink(ui("지식 #") + fact.id + " · " + factText(fact) + ui(" · 원문 #") + fact.turn, fact.turn));
        list.append(item);
      }
      content.append(element("strong", ui("참고한 지식")), list);
    }
    if (turn.status === "done" && turn.reply) {
      const tools = element("div", undefined, "reply-actions");
      tools.append(copyButton(turn.reply));
      if (window.BotzipGraph) tools.append(captureButton(turn, "reply"));
      if (isFolder && available(codeBot)) tools.append(button(codeBot + ui("에게 전달"),
        () => draft(codeBot, ui("이 폴더 목록을 바탕으로 프로젝트 구조를 설명해 줘."), turn.id), "handoff text-action"));
      content.append(tools);
    }
    reply.append(avatar([turn.bot]), content);
    box.append(reply);
    return box;
  }

  function renderChat() {
    const area = $("scroll"), messages = $("messages");
    const atBottom = !messages.childElementCount || area.scrollHeight - area.scrollTop - area.clientHeight < 80;
    const missingSource = sourceId() && !$("turn-" + sourceId());
    const ids = new Set();
    const mainTurns = new Set(room.turns.filter(turn => turn.bot === main).map(turn => turn.id));
    for (const turn of room.turns) {
      ids.add(turn.id);
      const delegated = mainTurns.has(turn.parent);
      const key = JSON.stringify([turn, available(codeBot), delegated, english()]);
      if (turnKeys.get(turn.id) === key) continue;
      turnKeys.set(turn.id, key);
      const old = $("turn-" + turn.id);
      const next = renderTurn(turn, delegated);
      if (old) {
        const focused = old.contains(document.activeElement);
        old.replaceWith(next);
        if (focused) next.focus({preventScroll:true});
      } else messages.append(next);
    }
    for (const id of turnKeys.keys()) {
      if (!ids.has(id)) { $("turn-" + id)?.remove(); turnKeys.delete(id); }
    }
    $("welcome").hidden = room.turns.length > 0;
    chatDirty = false;
    if (missingSource) revealSource(sourceId());
    else if (atBottom && !sourceId()) area.scrollTop = area.scrollHeight;
    controls();
  }

  async function refreshRoom() {
    if (!channel) return;
    const request = ++revision;
    const response = await fetch("/api/room?room=" + roomId, {
      cache:"no-store", headers:roomTag ? {"If-None-Match":roomTag} : {}
    });
    if (response.status === 304) {
      if (request === revision) connection();
      return;
    }
    const data = await readJSON(response);
    if (request !== revision) return;
    if (data.room !== roomId) throw Error(ui("요청한 대화방의 응답을 확인할 수 없습니다."));
    roomTag = response.headers.get("ETag");
    data.facts ??= [];
    const nextTurns = JSON.stringify(data.turns), nextFacts = JSON.stringify(data.facts);
    const cliChanged = room?.codex !== data.codex || room?.mainNeedsCodex !== data.mainNeedsCodex;
    const optionsChanged = JSON.stringify(room?.compare) !== JSON.stringify(data.compare);
    room = data;
    if (returnMention !== null) {
      const name = returnMention;
      returnMention = null;
      const url = new URL(location.href);
      url.searchParams.delete("mention");
      history.replaceState(null, "", url);
      if (available(name)) draft(name, "");
      else feedback.textContent = ui("이 방의 팀원 목록에서 초대 상태를 확인하세요.");
    }
    if (cliChanged) cliState();
    if (cliChanged || optionsChanged) controls();
    connection();
    if (turnsKey === nextTurns && factsKey === nextFacts) return;
    chatDirty ||= turnsKey !== nextTurns;
    graphDirty = true;
    turnsKey = nextTurns;
    factsKey = nextFacts;
    if ((factId !== null && !room.facts.some(f => f.id === factId)) ||
        (parentId !== null && !room.turns.some(t => t.id === parentId && t.status === "done" && t.reply))) {
      parentId = factId = null;
      feedback.textContent = ui("첨부한 자료가 사라져 해제했습니다. 전송할 내용을 확인하세요.");
    }
    syncView();
    controls();
  }

  form.onsubmit = async event => {
    event.preventDefault();
    controls();
    if ($("send").disabled) return;
    const body = input.value.trim();
    if (!retry || retry.body !== body || retry.parent !== parentId || (retry.fact ?? null) !== factId ||
        JSON.stringify(retry.compare ?? []) !== JSON.stringify(targets)) {
      retry = {body, room:roomId, parent:parentId, token:crypto.randomUUID()};
      if (english()) retry.language = "en";
      if (factId !== null) retry.fact = factId;
      if (targets.length) retry.compare = targets;
    }
    busy = true;
    controls();
    feedback.textContent = ui("보내는 중…");
    try {
      await api("/api/messages", retry);
      retry = null;
      targets = [];
      input.value = "";
      parentId = factId = null;
      feedback.textContent = ui("대화가 저장되었습니다.");
      await refreshRoom().catch(() => connection(ui("저장한 대화를 다시 불러오는 중입니다.")));
      loadWorkspace().catch(workspaceError);
    } catch (err) {
      feedback.textContent = err instanceof TypeError ? ui("서버 연결을 확인한 뒤 다시 보내세요.") : err.message;
    } finally {
      busy = false;
      controls();
      if (!graphView && !document.querySelector("dialog[open]") &&
          (document.activeElement === document.body || form.contains(document.activeElement))) input.focus();
    }
  };

  async function watch() {
    try {
      if (!workspace || (!document.hidden && Date.now() >= workspaceDue)) {
        await loadWorkspace().catch(workspaceError);
      }
      if (channel) await refreshRoom();
      else if (workspace) connection(ui("대화방을 찾을 수 없습니다. 채팅 목록에서 대화방을 선택하세요."));
    } catch (err) {
      connection(err instanceof TypeError ? ui("로컬 서버에 연결할 수 없습니다.") : err.message);
    } finally {
      setTimeout(watch, document.hidden ? 6000 : 1500);
    }
  }
  syncView();
  controls();
  watch();
})();
