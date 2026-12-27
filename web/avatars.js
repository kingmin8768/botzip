"use strict";

window.BotzipUI = (() => {
  const codeBot = "코드봇";
  const characters = new Map([["폴더봇", "folder"], [codeBot, "code"], ["할 일 정리", "todo"], ["링크 모음", "links"]]);

  function glyph(name, type = "icon") {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS(svg.namespaceURI, "use");
    use.setAttribute("href", "/icons.svg#" + name);
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add(type);
    svg.append(use);
    return svg;
  }

  function avatar(names, group = false) {
    const icon = document.createElement("span");
    icon.className = group ? "chat-avatar group-avatar" : "chat-avatar";
    icon.setAttribute("aria-hidden", "true");
    for (const name of names.slice(0, group ? 2 : 1)) {
      if (name === "메인") {
        const logo = document.createElement("img");
        logo.alt = "";
        logo.src = "/botzip.svg";
        icon.append(logo);
      } else {
        const mark = glyph(characters.get(name) || "bot", "character");
        mark.dataset.color = [...name].reduce((sum, letter) => sum + letter.codePointAt(0), 0) % 5;
        icon.append(mark);
      }
    }
    if (!icon.childElementCount) icon.append(glyph("chat"));
    return icon;
  }

  return {avatar, glyph, codeBot};
})();
