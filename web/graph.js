(() => {
  "use strict";

  const {t:ui} = window.BotzipLocale;
  const views = new WeakMap();
  const fields = ["subject", "relation", "object"];
  const labels = ["주체", "관계", "대상"];
  const examples = ["검색봇", "사용", "SQLite"];
  let editor = null;

  // Cytoscape 3.35.0 checks this ID before injecting its positioning rule.
  // Supply the rule from graph.css under the hub's same-origin stylesheet CSP.
  const sheet = document.querySelector('link[rel="stylesheet"][href$="graph.css"]');
  if (sheet && !sheet.id) sheet.id = "__________cytoscape_stylesheet";

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function button(text, action) {
    const node = el("button", text);
    node.type = "button";
    node.onclick = action;
    return node;
  }

  function labeled(text, control) {
    const label = el("label", text);
    label.append(control);
    return label;
  }

  function sourceText(turn, source) {
    if (!turn || (source !== "body" && !(source === "reply" && turn.status === "done"))) return "";
    return typeof turn[source] === "string" ? turn[source] : "";
  }

  function origin(turn, source) {
    return "#" + turn.id + " " + (source === "reply" ? (turn.bot || ui("봇")) + ui(" 답변") : ui("내 메시지"));
  }

  // Suggestions are local, editable, and saved only when the user submits.
  function suggest(text) {
    const line = text.trim();
    if (/[\r\n]/u.test(line)) return [];
    const parts = line.split("→").map(s => s.trim());
    if (parts.length === 3 && parts.every(Boolean)) return parts;
    const korean = /^([\p{L}\p{N}_.-]+)(?:은|는) ([\p{L}\p{N}_.-]+)(?:을|를) 사용(?:한다|합니다|해요)\.?$/u.exec(line);
    if (korean) return [korean[1], "사용", korean[2]];
    const english = /^([\w-]+) uses ([\w-]+)\.?$/i.exec(line);
    return english ? [english[1], "uses", english[2]] : [];
  }

  async function post(path, data) {
    const response = await fetch(path, {method: "POST",
      headers: {"Content-Type": "application/json", "X-Botzip": "1"}, body: JSON.stringify(data)});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || ui("요청을 처리하지 못했습니다."));
    return result;
  }

  function suggestions(session, inputs) {
    const panel = el("div", undefined, "kg-suggestions");
    const notice = el("p", ui("아래 버튼을 누르면 선택한 메시지의 원문 발췌를 내 Codex 계정으로 보냅니다."));
    notice.id = "kg-suggestion-notice";
    const status = el("p");
    status.setAttribute("role", "status");
    const options = el("ul");
    const request = button(ui("Codex로 관계 제안받기"), async () => {
      request.disabled = true;
      status.textContent = ui("Codex에 관계를 요청하고 있습니다…");
      options.replaceChildren();
      try {
        const {room, turn, source} = session;
        const result = await post("/api/fact-suggestions", {room, turn, source});
        if (!session.dialog.open || editor !== session) return;
        const choices = result.suggestions.filter(item => item &&
          [...fields, "quote"].every(key => typeof item[key] === "string" && item[key].trim())).slice(0, 4);
        for (const item of choices) {
          const option = button(fields.map(key => item[key]).join(" → "), () => {
            fields.forEach((key, i) => { inputs[i].value = item[key]; });
            inputs[0].focus();
          });
          option.append(el("q", item.quote));
          const li = el("li");
          li.append(option);
          options.append(li);
        }
        status.textContent = choices.length ? ui("관계를 선택한 뒤 아래에서 내용을 수정하고 저장하세요.") :
          ui("원문에서 제안할 관계를 찾지 못했습니다. 아래에 직접 입력할 수 있습니다.");
      } catch (error) {
        status.textContent = error instanceof TypeError ? ui("관계 제안을 불러오지 못했습니다. 직접 입력하거나 다시 요청하세요.") : error.message;
      } finally {
        request.disabled = false;
      }
    });
    request.setAttribute("aria-describedby", notice.id);
    panel.append(notice, request, status, options);
    return panel;
  }

  function capture({room, turn, source, onChange}, fact) {
    const text = sourceText(turn, source);
    if (!text.trim()) return;
    editor?.dialog.close();
    const dialog = el("dialog", undefined, "kg-editor");
    const session = {dialog, room, turn: turn.id, source, text, fact};
    editor = session;
    dialog.setAttribute("aria-label", fact ? ui("관계 수정") : ui("관계 추가"));
    const form = el("form");
    const heading = el("h2", fact ? ui("관계 수정") : ui("관계 추가"));
    const proposed = fact ? fields.map(key => fact[key]) : suggest(text);
    const inputs = fields.map((_, i) => {
      const input = el("input");
      input.required = true;
      input.maxLength = 160;
      input.value = proposed[i] || "";
      input.placeholder = ui(examples[i]);
      return input;
    });
    const group = el("div", undefined, "kg-fields");
    group.append(...inputs.map((input, i) => labeled(ui(labels[i]), input)));
    const status = el("p", "", "kg-error");
    status.setAttribute("role", "alert");
    const submit = el("button", ui("관계 저장"), "kg-primary");
    submit.type = "submit";
    const actions = el("div", undefined, "kg-actions");
    actions.append(button(ui("취소"), () => dialog.close()), submit);
    form.append(heading, el("p", origin(turn, source)), el("blockquote", text));
    if (!fact) form.append(suggestions(session, inputs));
    form.append(el("p", ui("원문에서 연결할 두 대상과 그 관계를 입력하세요. 예: 검색봇 → 사용 → SQLite")),
      group, status, actions);
    form.onsubmit = async event => {
      event.preventDefault();
      if (submit.disabled) return;
      const data = {room, turn: turn.id, source};
      if (fact) data.id = fact.id;
      fields.forEach((key, i) => { data[key] = inputs[i].value.trim(); });
      submit.disabled = true;
      status.textContent = "";
      try {
        const result = await post("/api/facts", data);
        if (!Number.isInteger(result.id)) throw Error(ui("저장에 실패했습니다."));
      } catch (error) {
        status.textContent = error instanceof TypeError ? ui("서버 연결을 확인한 뒤 다시 저장하세요.") : error.message;
        submit.disabled = false;
        return;
      }
      if (editor === session && dialog.open) {
        dialog.close();
        onChange();
      }
    };
    dialog.addEventListener("close", () => {
      if (editor === session) editor = null;
      dialog.remove();
    }, {once: true});
    dialog.append(form);
    document.body.append(dialog);
    dialog.showModal();
    inputs[0].focus();
  }

  function graphView(container) {
    const root = el("div", undefined, "kg-view");
    const tools = el("div", undefined, "kg-tools");
    const search = el("input");
    search.type = "search";
    search.placeholder = ui("이름 또는 관계 검색");
    const entity = el("select");
    tools.append(labeled(ui("관계 검색"), search), labeled(ui("항목 선택"), entity));
    const canvas = el("div", undefined, "kg-canvas");
    canvas.setAttribute("aria-hidden", "true");
    const count = el("p", "", "kg-count");
    count.setAttribute("role", "status");
    const list = el("ul", undefined, "kg-facts");
    const picker = el("select");
    const add = button(ui("관계 추가"), () => {
      const [turn, source] = picker.value.split("/");
      capture({room: data.room, turn: turns.get(Number(turn)), source, onChange: data.onChange});
    });
    const captureBar = el("div", undefined, "kg-add");
    captureBar.append(labeled(ui("출처"), picker), add);
    const fit = button(ui("화면에 맞추기"), () => cy?.fit(undefined, 26));
    const heading = el("div", undefined, "kg-heading");
    heading.append(el("h2", ui("지식 그래프")), fit);
    root.append(heading, tools, canvas, count, list, captureBar,
      el("p", ui("메시지나 봇 답변에 ‘검색봇 → 사용 → SQLite’처럼 한 줄에 관계 하나를 쓰면 자동으로 저장됩니다. 일반 문장은 출처를 골라 직접 연결하세요."), "kg-hint"));
    container.replaceChildren(root);
    let data, turns, cy, signature, sourceSignature;
    let visible = [], selected = "";

    function showList() {
      const rows = selected ? visible.filter(f => f.subject === selected || f.object === selected) : visible;
      count.textContent = rows.length ? (selected ? selected + " · " : "") + ui("관계 ") + rows.length + ui("개") :
        data.facts.length ? ui("조건에 맞는 관계가 없습니다.") : ui("이 방에 저장된 관계가 없습니다.");
      list.replaceChildren(...rows.map(f => {
        const item = el("li");
        const actions = el("div", undefined, "kg-actions");
        actions.append(button(origin(turns.get(f.turn), f.source) + ui(" 보기"), () => data.onSource(f.turn)),
          button(ui("이 관계로 질문"), () => data.onAsk(f)),
          button(ui("수정"), () => capture({room: data.room, turn: turns.get(f.turn), source: f.source,
            onChange: data.onChange}, f)));
        item.append(el("span", [f.subject, f.relation, f.object].join(" → ")), actions);
        return item;
      }));
    }

    function select(name) {
      selected = name;
      entity.value = name;
      if (cy) {
        cy.elements().removeClass("kg-linked kg-selected");
        const node = cy.getElementById("n:" + name);
        if (name) {
          node.addClass("kg-selected");
          node.connectedEdges().addClass("kg-linked");
        }
      }
      showList();
    }

    function draw() {
      const query = search.value.toLowerCase().trim();
      visible = data.facts.filter(f => fields.some(key => f[key].toLowerCase().includes(query)));
      const names = [...new Set(visible.flatMap(f => [f.subject, f.object]))];
      entity.replaceChildren(new Option(ui("모든 항목"), ""), ...names.map(name => new Option(name, name)));
      if (!names.includes(selected)) selected = "";
      if (cy) cy.destroy();
      cy = null;
      canvas.hidden = fit.hidden = !names.length || !window.cytoscape;
      tools.hidden = !data.facts.length;
      if (names.length && window.cytoscape) {
        cy = window.cytoscape({
          container: canvas,
          elements: [...names.map(name => ({data: {id: "n:" + name, label: name}})),
            ...visible.map(f => ({data: {id: "e:" + f.id, source: "n:" + f.subject,
              target: "n:" + f.object, label: f.relation}}))],
          layout: {name: "circle", padding: 26, avoidOverlap: true},
          maxZoom: 2.5, autounselectify: true, boxSelectionEnabled: false,
          style: [
            {selector: "node", style: {label: "data(label)", "font-size": 15, "font-weight": 650,
              "font-family": "Pretendard Variable, sans-serif", color: "#095c50", "text-valign": "center",
              shape: "round-rectangle", "background-color": "#dcf7ef", "border-color": "#61b6a2", "border-width": 1.5,
              "text-wrap": "ellipsis", "text-max-width": 134,
              width: node => Math.min(156, 28 + [...node.data("label")].length * 15), height: 42}},
            {selector: "edge", style: {label: "data(label)", "font-size": 14, color: "#425b67",
              "font-family": "Pretendard Variable, sans-serif", "curve-style": "bezier",
              width: 2, "line-color": "#93aeb3", "target-arrow-shape": "triangle",
              "target-arrow-color": "#71949a", "text-background-color": "#f6fafb", "text-background-padding": 5,
              "text-background-opacity": 1, "text-wrap": "ellipsis", "text-max-width": 104}},
            {selector: ".kg-selected", style: {"background-color": "#087869", "border-color": "#087869", color: "#fff"}},
            {selector: ".kg-linked", style: {"line-color": "#087869", "target-arrow-color": "#087869", width: 3}}
          ]
        });
        cy.on("tap", "node", e => select(e.target.data("label")));
        cy.on("tap", e => { if (e.target === cy) select(""); });
        arrangeGraph();
      }
      select(selected);
    }

    function arrangeGraph() {
      const nodes = cy.nodes().sort((a, b) => b.degree() - a.degree());
      const narrow = canvas.clientWidth < 540;
      // A hub with a few neighbours can use the whole canvas without shrinking the labels.
      if (nodes.length === 2) {
        nodes[0].position({x: 0, y: 0});
        nodes[1].position(narrow ? {x: 0, y: 185} : {x: 420, y: 0});
      } else if (nodes.length >= 3 && nodes.length <= 5 && nodes[0].degree() >= nodes.length - 1) {
        const x = narrow ? 96 : 240, y = narrow ? 142 : 107;
        const points = [[0,0], [-x,-y], [x,y], [x,-y], [-x,y]];
        nodes.forEach((node, i) => node.position({x: points[i][0], y: points[i][1]}));
      }
      cy.fit(undefined, 24);
    }

    search.oninput = draw;
    entity.onchange = () => select(entity.value);
    const resize = new ResizeObserver(() => {
      if (cy && canvas.clientWidth && canvas.clientHeight) {
        cy.resize();
        arrangeGraph();
      }
    });
    resize.observe(canvas);

    function update(next) {
      turns = new Map(next.turns.map(t => [t.id, t]));
      data = {...next, facts: next.facts.filter(f => sourceText(turns.get(f.turn), f.source))};
      const choices = [];
      for (const turn of [...turns.values()].reverse()) {
        for (const source of ["body", "reply"]) {
          const text = sourceText(turn, source);
          if (text.trim()) choices.push([origin(turn, source) + " · " + text.slice(0, 45),
            turn.id + "/" + source]);
        }
      }
      const sources = JSON.stringify(choices);
      if (sources !== sourceSignature) {
        sourceSignature = sources;
        const old = picker.value;
        picker.replaceChildren(...choices.map(([name, value]) => new Option(name, value)));
        if (choices.some(([, value]) => value === old)) picker.value = old;
        captureBar.hidden = !choices.length;
      }
      const snapshot = JSON.stringify(data.facts);
      if (snapshot !== signature) {
        signature = snapshot;
        draw();
      }
    }
    return {root, update, destroy() { resize.disconnect(); cy?.destroy(); }};
  }

  function render(container, data) {
    if (editor?.dialog.open && (editor.room !== data.room ||
        sourceText(data.turns.find(t => t.id === editor.turn), editor.source) !== editor.text ||
        (editor.fact && !data.facts.some(f => f.id === editor.fact.id &&
          fields.every(key => f[key] === editor.fact[key]))))) {
      editor.dialog.close();
    }
    let view = views.get(container);
    if (!view || view.room !== data.room || view.root.parentNode !== container) {
      view?.destroy();
      view = graphView(container);
      view.room = data.room;
      views.set(container, view);
    }
    view.update(data);
  }

  window.BotzipGraph = {render, capture};
})();
