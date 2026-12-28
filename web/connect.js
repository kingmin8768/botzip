"use strict";

(() => {
  const {t:ui, english} = window.BotzipLocale;
  const $ = id => document.getElementById(id);
  const room = Number(new URLSearchParams(location.search).get("room") ?? 1);
  const roomURL = "/?room=" + room;
  const base = "/api/connections";
  const statuses = {
    verified:ui("연결 확인됨"), manual:ui("사용자 전달"), awaiting_pair:ui("외부 앱 연결 대기"),
    paired:ui("수신함 연결됨"), key_required:ui("토큰 입력 필요"), disconnected:ui("연결 해제됨"),
    automatic:ui("자동 호출 사용 중"), offline:ui("자동 실행 대상 사용 불가")
  };
  const privateConfigs = new Map();
  let connections = [], runners = [], selectedId = null, busy = false, revision = 0, timer;
  let mainId;
  let localModels = {};
  const exampleURL = "http://127.0.0.1:9090/ask";
  const exampleHelp = ui("Windows는 examples/word_count.cmd, Mac은 examples/word_count.command를 여세요. Linux는 봇집 폴더에서 sh start.sh --word-count를 실행하세요. 창은 열어 두고 토큰은 비워 두세요.");
  let activeMethod = "mcp", editingMethod = false;
  let servers = [], discovery = null, newTargetFor = null, presetLocalServer = "", presetTool = "";
  const methods = {
    subscription:[ui("구독 계정"), ui("이 PC에 로그인한 CLI 계정 사용"), "terminal"],
    mcp:[ui("기존 봇"), ui("MCP 도구로 봇을 직접 호출"), "plug"],
    http:[ui("봇 API"), ui("봇의 HTTP 게이트웨이에 요청"), "link"],
    openai:[ui("모델 API"), ui("API 키와 모델 ID로 연결"), "braces"],
    device:[ui("내 기기"), ui("Windows, Mac, Linux에서 작업 실행"), "monitor"],
    paired:[ui("외부 앱 수신함"), ui("연결한 앱이 요청을 가져가서 회신"), "chat"],
    manual:[ui("사용자 전달"), ui("원래 대화에 요청과 답변을 직접 전달"), "letter"]
  };
  const targetKinds = ["mcp", "http", "subscription"];
  const selected = () => connections.find(c => c.id === selectedId);
  const ready = c => c && ["verified", "automatic", "manual", "paired"].includes(c.status);
  const kindLabel = kind => methods[kind]?.[0] || kind;

  function el(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function symbol(name) {
    const node = document.createElement("span");
    node.className = "symbol " + name;
    node.setAttribute("aria-hidden", "true");
    return node;
  }

  function showMethods() {
    editingMethod = false;
    $("picker").hidden = false;
    $("create-form").hidden = true;
    $("agent-methods").hidden = !!newTargetFor;
    $("quick-start").hidden = !!newTargetFor;
    for (const button of document.querySelectorAll("[data-method]")) {
      button.disabled = !!newTargetFor && !targetKinds.includes(button.dataset.method);
    }
    $("methods").querySelector("button:not(:disabled)")?.focus();
  }

  for (const [kind, [name, description, icon]] of Object.entries(methods)) {
    const button = el("button", "");
    button.type = "button";
    button.dataset.method = kind;
    const copy = el("span", "");
    copy.append(el("strong", name), el("small", description));
    button.append(symbol(icon), copy);
    button.onclick = () => {
      activeMethod = kind;
      presetLocalServer = "";
      presetTool = "";
      $("create-form").reset();
      $("server-settings").open = true;
      resetModels();
      drawServers(servers);
      if (!servers.some(s => s.installed)) $("mcp-source").value = "remote";
      resetDiscovery();
      $("connection-feedback").textContent = "";
      renderKind();
      editingMethod = true;
      $("picker").hidden = true;
      $("create-form").hidden = false;
      $("label").focus();
    };
    $(["paired","manual"].includes(kind) ? "passive-methods" : "methods").append(button);
  }
  $("back-methods").onclick = showMethods;

  function modelSource() {
    return Object.keys(localModels).find(name => $("endpoint").value.trim() === localModels[name] + "/chat/completions");
  }

  function resetModels() {
    $("preset-help").textContent = $("model-status").textContent = "";
    $("model-options").hidden = true;
    $("manual-model").hidden = false;
    try { $("server-host").textContent = new URL($("endpoint").value).host; }
    catch { $("server-host").textContent = ""; }
    $("available-models").replaceChildren();
    $("list-models").hidden = !modelSource();
    $("structured-plans").checked = Boolean(modelSource());
  }

  for (const button of document.querySelectorAll("[data-preset]")) {
    button.onclick = () => {
      const name = button.dataset.preset;
      const example = name === "글자봇";
      document.querySelector(example ? "[data-method=http]" : "[data-method=openai]").click();
      $("label").value = name;
      const api = name === "OpenAI" ? "https://api.openai.com/v1" : localModels[name];
      if (!example && !api) {
        $("preset-help").textContent = ui("로컬 모델 설정을 불러올 수 없습니다. 봇집을 다시 시작하세요.");
        return;
      }
      $("endpoint").value = example ? exampleURL : api + "/chat/completions";
      $("server-settings").open = !example && !localModels[name];
      resetModels();
      $("method-title").textContent = name + ui(" 연결");
      if (example) {
        $("preset-help").textContent = exampleHelp;
      } else if (localModels[name]) {
        $("preset-help").textContent = name + ui("의 로컬 서버를 켠 뒤 모델 목록을 불러오세요. 목록 조회에는 토큰을 보내지 않아요. 서버가 인증을 요구하면 모델 ID를 직접 입력하세요.");
        $("model-timeout").value = "120";
      } else {
        $("preset-help").textContent = ui("Chat Completions를 지원하는 모델 ID와 API 키가 필요해요. 키는 아래 Bearer 토큰 칸에 입력하세요.");
      }
    };
  }

  $("server-settings").addEventListener("invalid", () => { $("server-settings").open = true; }, true);
  $("endpoint").oninput = () => {
    $("token").value = "";
    $("method-title").textContent = methods[activeMethod][0] + ui(" 연결");
    resetModels();
  };
  $("list-models").onclick = () => run("model-status", ui("모델 목록을 확인하고 있어요…"), async () => {
    const provider = modelSource();
    if (!provider) return;
    $("model-options").hidden = true;
    $("manual-model").hidden = false;
    const {models} = await request("/models", {room, provider});
    if (!models.length) throw Error(provider + ui("에 대화 모델을 준비한 뒤 다시 불러오세요."));
    $("available-models").replaceChildren(new Option(ui("모델 선택 또는 직접 입력"), ""), ...models.map(id => new Option(id, id)));
    $("model-options").hidden = false;
    $("model-status").textContent = models.length + ui("개를 찾았어요. 대화가 가능한 모델을 고르세요.");
  });
  $("available-models").onchange = () => {
    $("model").value = $("available-models").value;
    $("manual-model").hidden = Boolean($("model").value);
  };
  $("model").oninput = () => { $("available-models").value = $("model").value; };

  const agentPresets = {
    "피클": {
      route: ui("피클에서 비공개 Google 시트를 읽고 답을 기록하는 예약 작업이 가능한지 먼저 확인하세요. @메인은 배정 후 최대 15분 기다립니다."),
      bridge: {
        prefix: ui("참고 오픈소스 브리지: "),
        links: [
          { text: "DeclanJeon/pickle-bridge", url: "https://github.com/DeclanJeon/pickle-bridge" },
          { text: "techinpark/pickle-desk", url: "https://github.com/techinpark/pickle-desk" }
        ],
        suffix: ui(" (구글 시트 우편함 방식)")
      },
      direct: null,
      prompt: [
        "내 로컬 봇집(Botzip) 채팅방과 연결하려고 해. 먼저 이 계정의 Google 연결 상태와 예약 작업(최소 주기) 지원 여부를 확인해 줘.",
        "연결 전 내가 해야 할 승인·권한 부여(Google 연결, 전용 시트 편집 공유 등)가 있으면 한 번에 목록으로 알려주고, 비밀 키나 비밀번호는 채팅에 입력하라고 하지 마.",
        "준비가 되면 아래 비공개 Google 시트의 Tasks 탭(A:H 열: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)을 이 계정에서 가능한 가장 짧은 간격으로 확인하는 예약 작업을 만들어 줘. 5분 미만으로 실제 저장되는지 확인하고 적용된 간격과 다음 실행 시간을 알려줘.",
        "규칙: Status가 pending인 행을 하나 찾으면 해당 행만 running으로 바꾸고 Task를 처리한 뒤, Reply와 Result에 답을 쓰고 Status를 done(불가 시 Reply에 이유를 적고 failed)으로 바꿔 줘. 기존 Id·Task와 다른 행은 절대 수정하지 마. 설정 후 테스트 행 1개로 정상 동작을 검증해 줘.",
        "전용 시트 URL: [여기에 비공개 Google 시트 URL 입력]"
      ].join("\n")
    },
    "Muse": {
      route: ui("계정이 예약 작업으로 전용 시트를 처리할 수 있으면 내장 연결을 사용하세요. Windows에서는 muse4ai의 HTTP MCP를 사용할 수 있습니다."),
      bridge: {
        prefix: ui("참고 오픈소스 브리지: "),
        links: [
          { text: "andrew-babo/muse4ai", url: "https://github.com/andrew-babo/muse4ai" },
          { text: "usedhonda/muse-agent-bridge", url: "https://github.com/usedhonda/muse-agent-bridge" }
        ],
        suffix: ui(" (비공식 · 약관 확인 필요)")
      },
      direct: {
        method: "mcp",
        buttonLabel: ui("기존 봇(MCP·muse4ai)으로 연결"),
        apply: () => {
          presetTool = "muse_chat";
          $("mcp-source").value = "remote";
          drawMcpSource();
          $("mcp-url").value = "http://127.0.0.1:47821/mcp";
        }
      },
      prompt: [
        "내 로컬 봇집(Botzip)과 연결하려고 해. 이 계정에서 (1) Muse Mail 주소 및 발신 주소 인증, (2) 비공개 Google 시트 읽기·쓰기(또는 로컬 muse4ai MCP 브리지)가 가능한지 먼저 점검해 줘.",
        "내가 승인해야 할 항목과 확인된 발신 주소 설정 절차를 한 번에 알려주고, SMTP 비밀번호나 API 키는 절대 채팅에 요구하지 마(환경 변수 BOTZIP_MUSE_SMTP_PASSWORD에 직접 넣을게).",
        "봇집 내장 시트 연결을 쓰려면 아래 시트의 Tasks 탭(A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)을 예약으로 확인할 수 있는지 알려줘. 가능하면 pending 행의 Task를 처리하고 그 행의 Reply/Result와 Status(done 또는 failed)를 기록해 줘.",
        "전용 시트 URL: [여기에 비공개 Google 시트 URL 입력]"
      ].join("\n")
    },
    "vooy": {
      route: ui("전용 외부 호출 브리지는 확인되지 않았습니다. Recipe Studio의 사용자 원격 MCP 연결이나 전용 작업함(시트) 예약 읽기·쓰기 가능 여부를 먼저 확인하세요."),
      bridge: null,
      direct: null,
      prompt: [
        "내 로컬 봇집(Botzip)과 연결하려고 해. 현재 내 계정과 Recipe Studio에서 (1) 사용자 지정 원격 MCP 서버 연결, 또는 (2) 비공개 Google 시트(Tasks 탭, A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)를 예약으로 자동 읽고 쓰는 레시피를 만들 수 있는지 먼저 확인해 줘.",
        "자동 실행이 무인으로 가능한지, 아니면 사람 승인이 필요한지 사실 그대로 구분해서 알려주고, 필요한 계정 연결은 한 번에 안내해 줘(비밀 키는 채팅에 요구하지 마).",
        "가능한 경로가 확인되면 pending 행 하나만 running → done으로 처리하고 Reply/Result를 채우는 레시피를 구성해 테스트 1건을 검증해 줘."
      ].join("\n")
    },
    "키링": {
      route: ui("반복 작업은 지원하지만 전용 외부 호출 API·브리지는 확인되지 않았습니다. 작업함(시트) 자동 쓰기 가능 여부를 확인하거나 사용자 전달 방식으로 연결하세요."),
      bridge: null,
      direct: null,
      prompt: [
        "내 로컬 봇집(Botzip)과 연결하려고 해. 현재 내 키링 계정의 반복 작업 기능으로 외부 비공개 Google 시트(Tasks 탭, A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)를 주기적으로 읽고, 매 실행마다 사람 승인 없이 답을 기록할 수 있는지 먼저 확인해 줘.",
        "가능한 부분과 앱 정책·기능상 불가능한 부분을 과장 없이 한 번에 정리해 주고, API 키나 비밀번호는 채팅에 요구하지 마.",
        "자동 기록이 가능하다면 status가 pending인 행 하나만 처리해 Reply/Result와 done(또는 failed)을 적고 다른 행을 건드리지 않는 반복 작업을 설정해 테스트 1건을 확인해 줘."
      ].join("\n")
    },
    "Cue": {
      route: ui("공식 Manus v2 API(agent_relay.py cue)로 기존 Cue 에이전트의 메인 작업 ID에 직접 메시지를 보내고 구조화된 답변을 받습니다."),
      bridge: {
        prefix: ui("참고 CLI: "),
        links: [
          { text: "juan-xin-cai/manus-cli", url: "https://github.com/juan-xin-cai/manus-cli" }
        ],
        suffix: ui(" (봇집 기본은 내장 agent_relay.py cue 권장)")
      },
      direct: null,
      prompt: [
        "이 Cue 에이전트 스레드를 내 로컬 봇집(Botzip)의 `agent_relay.py cue` 워커와 연결하려고 해.",
        "이 스레드의 `task_id`와 Manus v2 API(`task.sendMessage`, `structured_output_result` 스키마 응답) 연동에 필요한 계정 조건을 점검해서 알려줘. API 키(`BOTZIP_MANUS_API_KEY`)는 내가 로컬 환경 변수에만 저장할 테니 채팅에서 묻지 마.",
        "봇집에서 `[Botzip botzip-...]` 형식의 요청이 들어오면 다른 프로젝트와 섞이지 않게 이 스레드 문맥으로 답을 반환하고, 실행 승인이나 사용자 입력이 필요한 단계가 있다면 Cue 쪽에서 어떻게 확인해야 하는지 안내해 줘."
      ].join("\n")
    },
    "Instinct": {
      route: ui("외부 호출용 공식 API·전용 Windows 브리지는 확인되지 않았습니다. 웹 대시보드의 원격 MCP(Streamable HTTP) 연결이나 승인된 채널 어댑터(gateway) 가능 여부를 확인하세요."),
      bridge: {
        prefix: ui("참고 사례: "),
        links: [
          { text: "Tygb99/discord-mac-ai-bridge", url: "https://github.com/Tygb99/discord-mac-ai-bridge" }
        ],
        suffix: ui(" (macOS iMessage 전용 비공식 사례 · 전용 API 미확인)")
      },
      direct: null,
      prompt: [
        "내 로컬 봇집(Botzip)과 연결하려고 해. 현재 내 Instinct 계정의 웹 대시보드(MCP Connections)에서 사용자 지정 원격 MCP 서버(Streamable HTTP)를 연결할 수 있는지, 또는 승인된 채널 어댑터로 외부 요청을 받아 회신할 수 있는지 확인해 줘.",
        "지원되는 연동 방식과 지원되지 않는 부분을 정확히 구분해 주고, 필요한 승인/설정 절차를 한 번에 안내해 줘. 토큰·비밀 키는 채팅에 요구하지 마.",
        "원격 MCP 연결이 가능하다면 봇집의 `botzip_inbox` / `botzip_reply` 도구나 공통 게이트웨이(`POST /jobs`) 흐름에 맞춰 테스트 1건을 검증해 줘."
      ].join("\n")
    },
    "Grok Bot": {
      route: ui("예약 루틴이 전용 시트를 처리하면 봇집 내장 연결이 답을 가져옵니다. 데스크톱 앱을 직접 호출하려면 로컬 MCP를 사용할 수 있습니다."),
      bridge: {
        prefix: ui("참고 오픈소스 브리지: "),
        links: [
          { text: "TheSethRose/grokbot-bridge", url: "https://github.com/TheSethRose/grokbot-bridge" },
          { text: "ScriptedAlchemy/grok-bot-cli", url: "https://github.com/ScriptedAlchemy/grok-bot-cli" }
        ],
        suffix: ui(" (비공식 · 데스크톱 앱 연동)")
      },
      direct: {
        method: "mcp",
        buttonLabel: ui("로컬 MCP(grokbot-bridge)로 연결"),
        apply: () => {
          presetLocalServer = "grokbot";
          presetTool = "grokbot_ask";
          $("mcp-source").value = "local";
          drawServers(servers);
        }
      },
      prompt: [
        "내 로컬 봇집(Botzip)과 연결하려고 해. 이 계정에서 Routine Triggers(웹훅 시작)와 비공개 Google 시트 읽기·쓰기(또는 로컬 grokbot-bridge MCP)가 가능한지 먼저 점검해 줘.",
        "웹훅 URL과 키는 내가 로컬 환경 변수(`BOTZIP_GROK_WEBHOOK_URL`, `BOTZIP_GROK_WEBHOOK_KEY`)에 저장할 테니 채팅에서 요구하지 말고, 필요한 권한 승인만 한 번에 알려줘.",
        "봇집 내장 시트 연결을 쓰려면 아래 시트의 Tasks 탭(A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)을 예약으로 확인하는 루틴을 만들어 줘. pending 행에만 답을 쓰고 Status를 done(실패 시 failed)으로 바꿔 테스트 1건을 확인해 줘.",
        "전용 시트 URL: [여기에 비공개 Google 시트 URL 입력]"
      ].join("\n")
    },
    "dots": {
      route: ui("내장 브리지로 Dot에 질문을 보내고 개인톡에서 최종 답을 받습니다."),
      bridge: {
        prefix: ui("참고 오픈소스 브리지: "),
        links: [
          { text: "uezo/dots-bridge", url: "https://github.com/uezo/dots-bridge" },
          { text: "beeper/chatgpt-dots", url: "https://github.com/beeper/chatgpt-dots" },
          { text: "Corvelis/dots-bridge-kit", url: "https://github.com/Corvelis/dots-bridge-kit" }
        ],
        suffix: ui(" (비공식 · 로컬 실행 권장)")
      },
      direct: {
        method: "openai",
        buttonLabel: ui("모델 API(dots-bridge)로 연결"),
        apply: () => {
          $("endpoint").value = "http://127.0.0.1:8766/v1/chat/completions";
          resetModels();
          $("model").value = "dots";
          $("model-timeout").value = "660";
        }
      },
      prompt: [
        "이 ChatGPT Dot을 내 로컬 봇집(Botzip) 채팅방과 연결하려고 해. 먼저 이 계정에서 (1) OpenAI MCP Events(`dots-bridge` 실시간 양방향 연동)가 가능한지, 아니면 (2) Google Drive 앱 + 예약 작업으로 비공개 시트(Tasks 탭)에 답을 쓸 수 있는지 확인해 줘.",
        "내가 허용해야 할 앱 연결·승인 범위를 한 번에 정리해서 알려주고, API 키나 인증 토큰은 절대 채팅에 입력하라고 하지 마.",
        "시트 방식을 쓰는 경우 Tasks 탭(A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)에서 pending 행 하나만 running → done으로 바꾸고 Reply/Result를 채우는 예약 작업을 설정해 테스트 1건을 검증해 줘(MCP Events가 가능하면 `dots-bridge` 연결 절차도 함께 안내해 줘).",
        "전용 시트 URL(시트 방식일 때): [여기에 비공개 Google 시트 URL 입력]"
      ].join("\n")
    }
  };

  function renderAgentBridge(bridge) {
    const target = $("agent-bridge");
    target.replaceChildren();
    if (!bridge) {
      target.textContent = ui("참고: 2026년 12월 기준 전용 외부 호출 오픈소스 브리지는 확인되지 않았습니다.");
      return;
    }
    target.append(document.createTextNode(bridge.prefix));
    bridge.links.forEach((item, index) => {
      if (index > 0) target.append(document.createTextNode(" · "));
      const link = document.createElement("a");
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = item.text;
      target.append(link);
    });
    if (bridge.suffix) target.append(document.createTextNode(bridge.suffix));
  }

  const relayModes = {
    "피클": ["sheets"],
    "Muse": ["sheets"],
    "vooy": ["sheets", "gateway"],
    "키링": ["sheets", "gateway"],
    "Cue": ["cue"],
    "Instinct": ["gateway"],
    "Grok Bot": ["sheets"],
  };
  const relayLabels = {sheets:ui("비공개 Google 시트"), cue:"Manus API", gateway:ui("승인된 게이트웨이")};

  function renderRelayMode() {
    const mode = $("relay-mode").value;
    for (const fieldset of $("relay-setup").querySelectorAll("[data-relay]")) {
      fieldset.hidden = fieldset.disabled = !fieldset.dataset.relay.split(" ").includes(mode);
    }
    $("relay-key-label").textContent = mode === "cue" ? ui("Manus API 키") : ui("게이트웨이 Bearer 키");
  }

  function renderAgentPreset() {
    const service = $("agent-service").value;
    const preset = agentPresets[service];
    if (!preset) return;
    $("agent-route").textContent = preset.route;
    renderAgentBridge(preset.bridge);
    $("agent-direct").hidden = !preset.direct;
    $("agent-direct").textContent = preset.direct?.buttonLabel || "";
    $("agent-prompt").value = preset.prompt;
    $("agent-prompt-note").textContent = "";
    $("relay-setup").reset();
    $("relay-chat").hidden = true;
    $("relay-status").textContent = "";
    const modes = relayModes[service] || [];
    $("relay-setup").hidden = !modes.length;
    $("relay-mode").replaceChildren(...modes.map(mode => new Option(relayLabels[mode], mode)));
    renderRelayMode();
    if (modes.length) {
      request("/relay").then(data => {
        if ($("agent-service").value !== service || busy) return;
        const saved = data.relays.find(item => item.service === service && item.room === room)
          || data.relays.find(item => item.service === service);
        if (!saved) return;
        $("relay-delegate").checked = saved.delegate;
        $("relay-chat").href = "/?room=" + encodeURIComponent(saved.room);
        $("relay-chat").hidden = false;
        $("relay-status").textContent = saved.detail || (saved.status === "running"
          ? ui("내장 워커가 실행 중입니다.") : ui("저장한 워커 설정을 다시 확인하세요."));
      }).catch(error => { $("relay-status").textContent = error.message; });
    }
    $("dots-setup").hidden = service !== "dots";
    if (service === "dots") {
      request("/dots").then(state => {
        if ($("agent-service").value !== "dots" || busy) return;
        if (!$("dots-public").value) $("dots-public").value = state.public_url;
        if (!$("dots-redirect").value) $("dots-redirect").value = state.redirect_uri;
        $("dots-port").textContent = state.bridge_port;
        $("dots-save").disabled = !state.running;
      }).catch(error => { $("dots-status").textContent = error.message; });
    } else {
      $("dots-owner").value = "";
      $("dots-oauth").hidden = true;
      setDotsOwnerVisible(false);
    }
  }

  function setDotsOwnerVisible(visible) {
    $("dots-owner").type = visible ? "text" : "password";
    $("dots-owner-toggle").setAttribute("aria-pressed", String(visible));
    $("dots-owner-toggle").textContent = visible ? ui("키 숨기기") : ui("키 표시");
  }

  $("agent-service").replaceChildren(...Object.keys(agentPresets).map(name => new Option(name)));
  $("agent-service").onchange = renderAgentPreset;
  renderAgentPreset();
  $("relay-mode").onchange = renderRelayMode;
  $("relay-setup").onsubmit = event => {
    event.preventDefault();
    const service = $("agent-service").value;
    const mode = $("relay-mode").value;
    const payload = {room, service, mode, consent:$("relay-consent").checked, delegate:$("relay-delegate").checked};
    if (mode === "sheets") {
      const input = $("relay-sheet").value.trim();
      const match = /^https:\/\/docs\.google\.com\/spreadsheets\/d\/([\w-]+)(?:[/?#]|$)/.exec(input);
      payload.sheet = match ? match[1] : input;
      payload.google_key = $("relay-google-key").value.trim();
      payload.install_google_auth = true;
    } else {
      if ($("relay-token").value) payload.secret = $("relay-token").value.trim();
      if (mode === "cue") payload.task = $("relay-task").value.trim();
      if (mode === "gateway") payload.url = $("relay-url").value.trim();
    }
    $("relay-token").value = "";
    run("relay-status", ui("내장 연결을 확인하고 개인톡을 준비하는 중…"), async () => {
      const result = await request("/relay", payload);
      $("relay-chat").href = "/?room=" + encodeURIComponent(result.room);
      $("relay-chat").hidden = false;
      $("relay-status").textContent = (result.delegate ? ui("초대한 단체방에서 @메인이 업무를 맡길 수 있습니다. ") : "") +
        ui("개인톡에서 테스트 메시지를 보내 외부 서비스의 회신을 확인하세요.");
      await refreshList();
    });
  };
  $("dots-owner-toggle").onclick = () => setDotsOwnerVisible($("dots-owner").type === "password");
  $("dots-setup").onsubmit = event => {
    event.preventDefault();
    run("dots-status", ui("내장 dots 브리지를 시작하는 중입니다. 첫 실행은 설치가 끝날 때까지 기다려 주세요."), async () => {
      const result = await request("/dots", {
        public_url: $("dots-public").value.trim(),
        redirect_uri: $("dots-redirect").value.trim()
      });
      $("dots-mcp").value = result.public_url + "/mcp";
      $("dots-owner").value = result.owner_key;
      setDotsOwnerVisible(false);
      $("dots-oauth").hidden = false;
      $("dots-save").disabled = !result.running;
      $("dots-status").textContent = ui("내장 브리지가 실행 중입니다. ChatGPT에서 OAuth 등록과 이벤트 구독을 마쳐 주세요.");
    });
  };
  $("dots-save").onclick = () => run("dots-status", ui("Dot의 실제 답변을 기다리는 중…"), async () => {
    const result = await request("/dots", {room});
    await refreshList();
    select(result.id);
  });
  $("agent-direct").onclick = () => {
    if (newTargetFor) return;
    const name = $("agent-service").value;
    const direct = agentPresets[name]?.direct;
    if (!direct) return;
    document.querySelector('[data-method="' + direct.method + '"]').click();
    $("label").value = name;
    direct.apply?.();
  };
  $("agent-pair").onclick = () => {
    if (newTargetFor) return;
    const name = $("agent-service").value;
    document.querySelector('[data-method="paired"]').click();
    $("label").value = $("service").value = name;
  };
  $("agent-manual").onclick = () => {
    if (newTargetFor) return;
    const name = $("agent-service").value;
    document.querySelector('[data-method="manual"]').click();
    $("label").value = $("service").value = name;
  };
  $("copy-agent-prompt").onclick = async () => {
    const field = $("agent-prompt");
    try {
      await navigator.clipboard.writeText(field.value);
      $("agent-prompt-note").textContent = ui("프롬프트를 복사했습니다. 해당 에이전트 채팅창에 붙여 넣고 [여기에 비공개 Google 시트 URL 입력] 같은 대괄호 항목만 바꿔 보내세요.");
    } catch {
      field.focus();
      field.select();
      $("agent-prompt-note").textContent = ui("복사할 프롬프트를 선택했습니다. 복사 단축키로 복사하세요.");
    }
  };

  async function request(path, payload) {
    const response = await fetch(base + path, payload === undefined ? {cache:"no-store"} : {
      method:"POST", headers:{"Content-Type":"application/json", "X-Botzip":"1"}, body:JSON.stringify(payload)
    });
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) throw Error(data?.error || ui("연결 서버의 응답을 확인하세요. (") + response.status + ")");
    return data;
  }

  function returnToChat(name) {
    location.assign(roomURL + "&mention=" + encodeURIComponent(name));
  }

  function renderRunner() {
    const runner = runners.find(r => r.id === $("runner").value);
    $("runner-help").textContent = runner
      ? [runner.installed ? ui("CLI 감지됨.") : ui("CLI 설치 필요."), ui(runner.help)].filter(Boolean).join(" ")
      : ui("허브가 제공하는 CLI가 없습니다.");
    if (activeMethod === "subscription") $("connect").disabled = !runner?.installed;
  }

  function mcpTarget() {
    return $("mcp-source").value === "local" ? {kind:"mcp", local:$("mcp-local").value} :
      {kind:"mcp", url:$("mcp-url").value.trim()};
  }

  function mcpPayload() {
    const spec = mcpTarget();
    const payload = {room, spec};
    if (spec.url && $("mcp-token").value) payload.secret = $("mcp-token").value;
    return payload;
  }

  function resetDiscovery() {
    discovery = null;
    $("mcp-tool").replaceChildren();
    $("mcp-field").replaceChildren();
    $("mcp-args").value = $("tool-description").textContent = $("discovery-status").textContent = "";
    $("mcp-mapping").disabled = $("mcp-mapping").hidden = true;
    if (activeMethod === "mcp") $("connect").disabled = true;
  }

  function drawMcpSource() {
    const local = $("mcp-source").value === "local";
    $("mcp-local-fields").hidden = $("mcp-local-fields").disabled = !local;
    $("mcp-remote-fields").hidden = $("mcp-remote-fields").disabled = local;
    $("discover").disabled = local && !servers.some(s => s.installed && s.id === $("mcp-local").value);
    const missingGrok = presetLocalServer === "grokbot" && !servers.some(s => s.installed && s.id === "grokbot");
    $("mcp-local-help").textContent = missingGrok ?
      ui("로컬 MCP 프로필에 grokbot 서버를 등록하세요. 연결 안내의 Windows 실행기 예시를 확인할 수 있습니다.") :
      !servers.some(s => s.installed) ?
      ui("허브 데이터 폴더의 outbound-mcp.local.json에 실행기를 등록하거나 HTTP(S) 서버 주소를 선택하세요.") :
      $("mcp-local").value === "codex" ? ui("이 서버에서는 로컬 Codex가 답합니다. 다른 봇을 부르려면 그 봇의 서버를 선택하세요.") : "";
  }

  function drawServers(list) {
    const previous = $("mcp-local").value;
    const firstLoad = !$("mcp-local").options.length;
    servers = list;
    const candidates = presetLocalServer ? list.filter(s => s.id === presetLocalServer) : list;
    const options = candidates.map(s => {
      const option = new Option(s.label + (s.installed ? "" : ui(" · 설치 필요")), s.id);
      option.disabled = !s.installed;
      return option;
    });
    $("mcp-local").replaceChildren(...(options.length ? options : [new Option(ui("등록된 서버 없음"), "")]));
    const available = candidates.filter(s => s.installed);
    $("mcp-local").value = available.find(s => s.id === previous)?.id || available[0]?.id || "";
    if (firstLoad && !available.length) $("mcp-source").value = "remote";
    if ($("mcp-source").value === "local" && $("mcp-local").value !== previous) resetDiscovery();
    drawMcpSource();
  }

  function drawTool() {
    const tool = discovery?.tools.find(t => t.name === $("mcp-tool").value);
    const fields = tool?.fields || [];
    $("tool-description").textContent = tool?.description || "";
    $("mcp-field").replaceChildren(...fields.map(f => new Option(f, f)));
    if (fields.length > 1) $("mcp-field").add(new Option(ui("문자열 필드 선택"), ""), 0);
    $("mcp-field").selectedIndex = 0;
    $("mcp-args").value = "";
    if (presetTool === "muse_chat" && tool?.name === presetTool && fields.includes("prompt")) {
      $("mcp-field").value = "prompt";
      $("mcp-args").value = JSON.stringify({wait_seconds: 50});
    } else if (presetTool === "grokbot_ask" && tool?.name === presetTool && fields.includes("message")) {
      $("mcp-field").value = "message";
      $("mcp-args").value = JSON.stringify({timeout_seconds: 100});
      $("tool-description").textContent += ui(" 추가 인수에 실제 봇 이름 또는 ID를 bot 값으로 넣으세요.");
    }
    $("connect").disabled = !$("mcp-field").value;
  }

  $("discover").onclick = () => {
    const payload = mcpPayload();
    if ("url" in payload.spec && !$("mcp-url").reportValidity()) return;
    resetDiscovery();
    run("discovery-status", ui("서버에서 도구 목록을 불러오는 중…"), async () => {
      const result = await request("/tools", payload);
      if (activeMethod !== "mcp" || JSON.stringify(mcpPayload()) !== JSON.stringify(payload)) return;
      const tools = result.tools.filter(t => t.name && (!presetTool || t.name === presetTool)
        && Array.isArray(t.fields) && t.fields.length);
      if (!tools.length) {
        $("discovery-status").textContent = presetTool ? presetTool + ui(" 도구를 찾지 못했습니다.")
          : ui("요청 본문을 받을 문자열 필드가 있는 도구를 찾지 못했습니다.");
        return;
      }
      discovery = {payload, tools};
      $("mcp-tool").replaceChildren(...tools.map(t => new Option(t.name, t.name)));
      if (tools.length > 1) $("mcp-tool").add(new Option(ui("호출할 도구 선택"), ""), 0);
      $("mcp-tool").selectedIndex = 0;
      $("mcp-mapping").hidden = $("mcp-mapping").disabled = false;
      $("discovery-status").textContent = ui("문자열 요청을 받는 도구 ") + tools.length + ui("개를 찾았습니다.");
      drawTool();
    });
  };

  function mcpSpec() {
    if (!discovery || JSON.stringify(mcpPayload()) !== JSON.stringify(discovery.payload)) {
      resetDiscovery();
      throw Error(ui("현재 서버에서 도구를 다시 찾아 주세요."));
    }
    const spec = {...mcpTarget(), tool:$("mcp-tool").value, field:$("mcp-field").value};
    if (!discovery.tools.find(t => t.name === spec.tool)?.fields.includes(spec.field)) {
      throw Error(ui("호출할 도구와 요청 본문을 받을 필드를 선택하세요."));
    }
    const value = $("mcp-args").value.trim();
    if (value) {
      let args;
      try { args = JSON.parse(value); } catch { throw Error(ui("고정 인자의 JSON 문법을 확인하세요.")); }
      if (!args || typeof args !== "object" || Array.isArray(args)) throw Error(ui("고정 인자는 JSON 객체로 입력하세요."));
      if (Object.hasOwn(args, spec.field)) throw Error(ui("요청 본문 필드는 고정 인자에서 빼 주세요."));
      if (Object.keys(args).length) spec.args = args;
    }
    return spec;
  }

  function renderKind() {
    const kind = activeMethod;
    $("method-title").textContent = methods[kind][0] + ui(" 연결");
    for (const group of document.querySelectorAll("[data-kinds]")) {
      group.hidden = group.disabled = !group.dataset.kinds.split(" ").includes(kind);
    }
    $("endpoint-help").textContent = kind === "openai"
      ? ui("OpenAI 호환 Chat Completions 요청을 받는 전체 주소와 제공자가 지정한 모델 ID를 입력하세요.")
      : ui('게이트웨이가 {agent, role, instruction, context}를 POST로 받고 {"reply":"답변"}을 반환해야 합니다.');
    $("endpoint").placeholder = kind === "openai" ? "https://…/v1/chat/completions" : "https://…";
    $("mcp-url").placeholder = "https://…/mcp";
    $("connect").textContent = kind === "manual" ? ui("사용자 전달 방식 저장") :
      kind === "paired" ? ui("비공개 MCP 설정 발급") : kind === "mcp" ? ui("도구 설정 확인 및 저장") : ui("연결 확인 및 저장");
    $("connect").disabled = kind === "mcp" && !$("mcp-field").value;
    renderRunner();
    drawMcpSource();
  }

  function drawLibrary() {
    $("saved-count").textContent = connections.length;
    $("saved").replaceChildren();
    if (!connections.length) $("saved").append(el("p", ui("저장된 연결이 없습니다.")));
    for (const c of connections) {
      const row = el("button", "");
      row.type = "button";
      row.className = "connection-row";
      row.setAttribute("aria-pressed", String(c.id === selectedId));
      const name = el("strong", c.label);
      row.append(symbol(methods[c.kind]?.[2] || "plug"), name);
      row.title = c.label + " · " + (statuses[c.status] || c.status);
      row.onclick = () => select(c.id);
      $("saved").append(row);
    }
  }

  function drawBotList(c) {
    $("bots").replaceChildren();
    for (const bot of c?.bots ?? []) {
      const row = el("div", "");
      row.className = "linked-bot";
      const info = el("div", "");
      info.className = "bot-info";
      info.append(el("strong", "@" + bot.name), el("small", bot.role));
      const invite = el("button", bot.invited ? ui("이 방에서 부르기") : ui("이 방에 초대"));
      invite.type = "button";
      invite.className = "secondary";
      invite.disabled = !ready(c);
      invite.onclick = () => run("bot-feedback", ui("초대 상태 확인 중…"), async () => {
        await request("/invite", {room, name:bot.name});
        returnToChat(bot.name);
      });
      row.append(window.BotzipUI.avatar([bot.name]), info, invite);
      $("bots").append(row);
    }
  }

  function drawAutomatic(c) {
    const legacy = c && ["manual", "paired"].includes(c.kind);
    $("automatic-form").hidden = !legacy;
    if (!legacy) return;
    const field = $("automatic-target");
    const targets = connections.filter(item => item.status === "verified" && targetKinds.includes(item.kind));
    const previous = field.value;
    field.replaceChildren(new Option(targets.length ? ui("같은 봇을 호출하는 연결 선택") : ui("새 자동 실행 연결을 먼저 추가하세요"), ""),
      ...targets.map(item => new Option(item.label + " · " + kindLabel(item.kind), item.id)));
    field.value = targets.some(t => t.id === previous) ? previous : c.automatic?.id || "";
    field.disabled = !targets.length || c.status === "disconnected";
    $("apply-target").disabled = field.disabled || !field.value || field.value === c.automatic?.id;
    $("restore-target").hidden = !c.automatic;
    $("automatic-current").textContent = c.status === "disconnected" ? ui("새 대상을 지정하려면 이 연결을 먼저 복구하세요.") : c.automatic ?
      ui("지정된 대상 · ") + c.automatic.label + " (" + (statuses[c.automatic.status] || c.automatic.status) + ")" :
      ui("현재 방식 · ") + kindLabel(c.kind);
  }

  function draw() {
    const c = selected();
    drawLibrary();
    $("page-title").textContent = c ? ui("연결 관리") : ui("연결 추가");
    $("intro").textContent = c ? ui("대화방에서 사용할 계정, 봇, 기기를 관리하세요.") : ui("계정이나 도구를 연결한 뒤 이 방에서 부를 봇을 만들 수 있어요.");
    $("create").hidden = !c;
    $("new-flow").hidden = !!c;
    $("picker").hidden = editingMethod;
    $("room-main").hidden = mainId === undefined;
    $("room-main").textContent = ui("이 방의 @메인 · ") + (mainId ?
      connections.find(item => item.id === mainId)?.label || ui("지정한 연결") : ui("기본 설정"));
    $("selected").hidden = !c;
    $("create-form").hidden = !!c || !editingMethod;
    $("bot-fields").disabled = !ready(c);
    $("add-bot").disabled = !ready(c);
    $("bot-count").textContent = c?.bots?.length ?? 0;
    $("bot-help").textContent = !ready(c) ? ui("연결을 확인하면 봇을 만들거나 초대할 수 있습니다.") :
      !c.bots.length ? ui("아직 연결된 봇이 없습니다. 이름과 역할을 정해 첫 봇을 만드세요.") : "";
    drawBotList(c);
    drawAutomatic(c);
    const pending = c?.kind === "paired" && c.status === "awaiting_pair";
    const json = pending ? privateConfigs.get(c.id) : "";
    $("config").value = json || "";
    $("private-config").hidden = !json;
    if (!c) return;
    const roomBots = c.bots.filter(bot => bot.invited).map(bot => "@" + bot.name);
    if (mainId === c.id) roomBots.unshift("@메인");
    const names = roomBots.length > 2 ? [roomBots[0], ui("그 외 ") + (roomBots.length - 1) + ui("개")] : roomBots;
    $("route").hidden = !names.length;
    $("route").setAttribute("aria-label", ui("이 연결을 사용하는 방의 봇: ") + roomBots.join(", "));
    $("destinations").replaceChildren(...names.map(n => el("span", n)));
    $("source-symbol").className = "symbol " + (methods[c.kind]?.[2] || "plug");
    $("selected-kind").textContent = kindLabel(c.kind);
    $("set-main").hidden = mainId === undefined || (mainId !== c.id &&
      !(c.status === "verified" && ["openai", "subscription"].includes(c.kind)));
    $("set-main").textContent = mainId === c.id ? ui("이 방의 @메인을 기본 설정으로 복원") : ui("이 방의 @메인으로 사용");
    $("selected-label").textContent = c.label;
    $("selected-state").textContent = statuses[c.status] || c.status;
    $("selected-state").classList.toggle("confirmed", ["verified","paired","automatic"].includes(c.status));
    $("detail").textContent = c.status === "automatic" ? ui("이 연결의 봇을 부르면 지정된 대상에서 요청을 실행합니다.") :
      c.status === "offline" ? ui("지정한 대상을 다시 연결하거나 다른 자동 실행 연결을 선택하세요.") :
      c.delegates?.length ? ui("이 방에서 @메인 배정 가능 · ") + c.delegates.join(", ") + ui(" · 실제 회신은 개인톡에서 확인하세요.") :
      c.status === "paired" ? ui("수신함만 연결되어 있습니다. 이 방에서 @메인이 배정하려면 외부 에이전트의 내장 연결과 초대 상태를 확인하세요.") :
      c.status === "key_required" ? ui("원래 접속 대상에 사용할 토큰을 다시 입력하세요.") : ui(c.detail) || "";
    $("pair-steps").hidden = !pending;
    $("pair-progress").textContent = pending && !json
      ? ui("기존 설정으로 앱에서 도구를 호출하세요. 비공개 설정을 잃어버렸으면 다시 발급받으세요.")
      : ui("설정 발급 완료 · 외부 앱의 첫 도구 호출을 기다리는 중입니다.");
    const needsKey = c.status === "key_required";
    if (needsKey || c.status === "disconnected") $("manage").open = true;
    $("recover").hidden = !(pending || needsKey || ["disconnected", "verified"].includes(c.status));
    $("recover-button").textContent = pending ? ui("대기 중인 설정 재발급") : needsKey ? ui("토큰으로 다시 연결") :
      c.status === "verified" ? ui("응답 다시 확인") : ui("다시 연결");
    const bearer = ["openai", "http"].includes(c.kind) || (c.kind === "mcp" && !!c.url);
    $("recover-key").hidden = !needsKey && !(c.status === "disconnected" && bearer);
    $("new-token").required = needsKey;
    $("disconnect").hidden = c.status === "disconnected";
  }

  function select(id) {
    editingMethod = false;
    $("manage").open = false;
    $("bot-form").hidden = true;
    $("add-bot").setAttribute("aria-expanded", "false");
    $("workspace").classList.remove("nav-open");
    $("rail-toggle").setAttribute("aria-expanded", "false");
    newTargetFor = null;
    selectedId = id;
    $("automatic-target").value = "";
    $("mcp-token").value = $("token").value = $("new-token").value = "";
    resetDiscovery();
    $("bot-form").reset();
    $("connection-feedback").textContent = $("bot-feedback").textContent = "";
    draw();
    schedulePoll();
    if (id) $("selected-label").focus();
    else showMethods();
  }

  function schedulePoll() {
    clearTimeout(timer);
    if (selected()?.status === "awaiting_pair") timer = setTimeout(load, document.hidden ? 6000 : 2000);
  }

  function load() {
    if (!busy) return refreshList();
  }

  async function refreshList() {
    const version = ++revision;
    try {
      const data = await request("?room=" + room);
      if (version !== revision) return;
      if (data.room !== room || !Array.isArray(data.connections)) throw Error(ui("요청한 방의 연결 목록을 확인할 수 없습니다."));
      $("room-title").textContent = data.room_name;
      document.title = ui("연결 · ") + data.room_name + ui(" · 봇집");
      const changed = $("workspace").disabled || mainId !== data.main_connection ||
        JSON.stringify(connections) !== JSON.stringify(data.connections);
      const firstLoad = mainId === undefined;
      localModels = data.local_models || {};
      mainId = data.main_connection;
      connections = data.connections;
      if (firstLoad && new URLSearchParams(location.search).get("new") !== "1")
        selectedId = mainId || connections.find(ready)?.id || connections[0]?.id || null;
      if (!selected()) selectedId = null;
      for (const id of privateConfigs.keys()) {
        if (!connections.some(c => c.id === id && ["awaiting_pair", "automatic", "offline"].includes(c.status))) privateConfigs.delete(id);
      }
      if (changed) draw();
      drawServers(data.mcp_servers || []);
      const previous = $("runner").value;
      runners = [...data.runners].sort((a, b) => Number(b.id === "codex") - Number(a.id === "codex"));
      $("runner").replaceChildren(...runners.map(r => new Option(r.label, r.id)));
      if (runners.some(r => r.id === previous)) $("runner").value = previous;
      renderRunner();
      $("aliases").replaceChildren(...data.ssh_aliases.map(host => new Option(host, host)));
      for (const node of document.querySelectorAll(".storage")) node.textContent = ui(data.secret_storage);
      $("load-error").hidden = true;
      $("workspace").disabled = busy;
    } catch (err) {
      if (version !== revision) return;
      $("load-error").firstElementChild.textContent = ui("연결 목록을 불러올 수 없습니다. ") + err.message;
      $("load-error").hidden = false;
    } finally {
      if (version === revision) schedulePoll();
    }
  }

  async function run(target, progress, work) {
    if (busy) return;
    busy = true;
    ++revision;
    clearTimeout(timer);
    $("workspace").disabled = true;
    $(target).classList.remove("failed");
    $(target).textContent = progress;
    try {
      await work();
      if ($(target).textContent === progress) $(target).textContent = "";
    } catch (err) {
      $(target).textContent = err instanceof TypeError ? ui("허브 연결을 확인하고 다시 시도하세요.") : ui(err.message);
      if (target === "connection-feedback" && !$("create-form").hidden && $("endpoint").value === exampleURL) {
        $(target).textContent += " " + exampleHelp;
      }
      $(target).classList.add("failed");
      $(target).scrollIntoView({block:"nearest"});
    } finally {
      busy = false;
      $("workspace").disabled = false;
      schedulePoll();
    }
  }

  const fields = {
    subscription:{runner:"runner"}, openai:{url:"endpoint", model:"model"}, http:{url:"endpoint"},
    paired:{service:"service"}, manual:{service:"service", url:"conversation"},
    device:{host:"host", project:"project", action:"action", platform:"platform"}
  };

  async function saveConnection(payload, spec) {
    const result = await request("/connect", payload);
    if (!result.id || !result.status) throw Error(ui("저장한 연결의 상태를 확인할 수 없습니다."));
    const index = connections.findIndex(c => c.id === result.id);
    const record = {...spec, ...(connections[index] || {bots:[]}), id:result.id,
      label:result.label, status:result.status, detail:result.detail};
    if (index < 0) connections.push(record);
    else connections[index] = record;
    if (result.config && result.status === "awaiting_pair") privateConfigs.set(result.id, JSON.stringify(result.config, null, 2));
    else privateConfigs.delete(result.id);
    const source = newTargetFor;
    if (!payload.id) {
      $("create-form").reset();
      if (!servers.some(s => s.installed)) $("mcp-source").value = "remote";
      renderKind();
      updateSetupCommand();
    }
    if (source && targetKinds.includes(record.kind) && record.status === "verified") {
      select(source);
      $("automatic-target").value = record.id;
      $("apply-target").disabled = false;
      $("connection-feedback").textContent = ui("새 연결을 저장했습니다. 모든 방에 적용하려면 ‘이 대상으로 지정’을 누르세요.");
    } else {
      select(result.id);
      if (!payload.id && ["openai", "http"].includes(spec.kind)) {
        $("bot-form").hidden = false;
        $("add-bot").setAttribute("aria-expanded", "true");
        if (spec.url === exampleURL) {
          $("bot-name").value = "글자봇";
          $("role").value = ui("입력한 문장의 글자 수와 어절 수를 확인합니다.");
        }
        $("bot-form").scrollIntoView({block:"nearest"});
      }
    }
    if (payload.id) await refreshList();
  }

  $("create-form").onsubmit = event => {
    event.preventDefault();
    const kind = activeMethod;
    run("connection-feedback", kind === "manual" ? ui("전달 방식 저장 중…") : ui("허브에 연결 요청 중…"), async () => {
      const spec = kind === "mcp" ? mcpSpec() : {kind};
      for (const [key, id] of Object.entries(fields[kind] || {})) {
        const value = $(id).value.trim();
        if (value) spec[key] = value;
      }
      if (kind === "openai" && $("model-timeout").value) {
        spec.timeout_seconds = $("model-timeout").valueAsNumber;
      }
      if (kind === "openai" && $("structured-plans").checked) spec.structured_plans = true;
      const payload = {room, label:$("label").value.trim(), spec};
      if (kind === "mcp" && spec.url && $("mcp-token").value) payload.secret = $("mcp-token").value;
      if (["openai", "http"].includes(kind) && $("token").value) payload.secret = $("token").value;
      await saveConnection(payload, spec);
    });
  };

  $("recover").onsubmit = event => {
    event.preventDefault();
    const c = selected();
    if (!c || !["awaiting_pair", "key_required", "disconnected", "verified"].includes(c.status)) return;
    if (c.status === "awaiting_pair" && !window.confirm(ui("기존 대기 중인 설정의 접근 키가 무효화됩니다. 새 설정을 발급할까요?"))) return;
    const payload = {room, id:c.id};
    if (!$("recover-key").hidden && $("new-token").value) payload.secret = $("new-token").value;
    run("connection-feedback", ui("다시 연결하는 중…"), () => saveConnection(payload, c));
  };

  $("disconnect").onclick = () => {
    const c = selected();
    if (!c || !window.confirm("‘" + c.label + ui("’ 연결을 해제할까요? 연결된 모든 봇의 접근이 중단되고 대화 기록은 유지됩니다."))) return;
    run("connection-feedback", ui("연결 해제 중…"), async () => {
      await request("/disconnect", {room, id:c.id});
      privateConfigs.delete(c.id);
      c.status = "disconnected";
      c.detail = "";
      select(c.id);
      await refreshList();
    });
  };

  $("automatic-target").onchange = () => {
    $("apply-target").disabled = !$("automatic-target").value || $("automatic-target").value === selected()?.automatic?.id;
  };

  function setAutomatic(target) {
    const id = selectedId;
    run("connection-feedback", ui("모든 방의 실행 방식을 저장하는 중…"), async () => {
      await request("/automatic", {room, id, target});
      $("automatic-target").value = "";
      await refreshList();
      $("connection-feedback").textContent = target ? ui("모든 방에 자동 실행 대상을 적용했습니다.") : ui("원래 전달 방식으로 복원했습니다.");
    });
  }
  $("automatic-form").onsubmit = event => {
    event.preventDefault();
    if (!$("apply-target").disabled) setAutomatic($("automatic-target").value);
  };
  $("restore-target").onclick = () => setAutomatic(null);
  $("new-target").onclick = () => {
    const c = selected();
    select(null);
    newTargetFor = c.id;
    showMethods();
    $("connection-feedback").textContent = "‘" + c.label + ui("’의 봇을 호출하는 MCP 도구, 봇 API 또는 전용 CLI를 연결하세요.");
  };

  $("set-main").onclick = () => {
    const c = selected();
    if (!c || $("set-main").hidden) return;
    const id = c.id === mainId ? null : c.id;
    run("connection-feedback", ui("이 방의 @메인 설정을 저장하는 중…"), async () => {
      await request("/main", {room, id});
      mainId = id;
      draw();
      $("connection-feedback").textContent = id ? ui("이 방의 @메인이 ‘") + c.label + ui("’ 연결을 사용합니다.") :
        ui("이 방의 @메인을 기본 설정으로 복원했습니다.");
    });
  };

  $("copy-config").onclick = async () => {
    const field = $("config");
    try {
      await navigator.clipboard.writeText(field.value);
      $("connection-feedback").textContent = ui("비공개 설정을 복사했습니다. 연결할 앱에 붙여 넣으세요.");
    } catch {
      field.focus();
      field.select();
      $("connection-feedback").textContent = ui("복사할 설정을 선택했습니다. 복사 단축키로 복사하세요.");
    }
  };

  $("bot-form").onsubmit = event => {
    event.preventDefault();
    if (!ready(selected())) return;
    const name = $("bot-name").value.trim(), role = $("role").value.trim();
    run("bot-feedback", ui("봇을 만들고 이 방에 초대하는 중…"), async () => {
      const bot = await request("/bot", {room, connection:selectedId, name, role});
      returnToChat(bot.name);
    });
  };

  $("create").onclick = () => select(null);
  $("add-bot").onclick = () => {
    const opening = $("bot-form").hidden;
    $("bot-form").hidden = !opening;
    $("add-bot").setAttribute("aria-expanded", String(opening));
    if (opening) $("bot-name").focus();
  };
  $("rail-toggle").onclick = () => {
    const open = $("workspace").classList.toggle("nav-open");
    $("rail-toggle").setAttribute("aria-expanded", String(open));
  };
  $("mcp-source").onchange = () => {
    $("mcp-token").value = "";
    resetDiscovery();
    drawMcpSource();
  };
  $("mcp-local").onchange = () => { resetDiscovery(); drawMcpSource(); };
  $("mcp-url").oninput = () => { $("mcp-token").value = ""; resetDiscovery(); };
  $("mcp-token").oninput = resetDiscovery;
  $("mcp-tool").onchange = drawTool;
  $("mcp-field").onchange = () => { $("connect").disabled = !$("mcp-field").value; };
  $("runner").onchange = renderRunner;
  function updateSetupCommand() {
    $("setup-command").textContent = $("platform").value === "windows" ? "python -I setup.py" : "python3 -I setup.py";
  }
  $("platform").onchange = updateSetupCommand;
  $("retry").onclick = load;
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  window.addEventListener("pageshow", event => { if (event.persisted) load(); });
  for (const link of document.querySelectorAll("[data-chat]")) link.href = roomURL;
  $("graph-link").href = roomURL + "&tab=graph";
  $("connect-link").href = "/connect?room=" + room;
  $("hub-address").textContent = location.host;
  renderKind();
  load();
})();
