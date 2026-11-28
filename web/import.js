// Задача з Голови: /?import=<текст>&from=<розділ Голови> → вікно з готовим текстом, вибір проєкту,
// «Додати в Зробити» (action add, стан todo). Запуск агентів — як завжди, «▶ Агентами».
window.ImportTask = (() => {
  const q = new URLSearchParams(location.search);
  const text = (q.get("import") || "").trim();
  if (!text) return {};
  const from = (q.get("from") || "").trim();
  history.replaceState(null, "", location.pathname + location.hash);   // текст не лишається в адресі й історії

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const lines = text.split(/\n/);
  let title = lines[0].trim(), body = lines.slice(1).join("\n").trim();
  if (title.length > 200) { body = (title + (body ? "\n\n" + body : "")); title = title.slice(0, 120).replace(/\s+\S*$/, "") + "…"; }
  if (from) body = (body ? body + "\n\n" : "") + `З Голови: ${from}`;
  const LAST = "agent-board-import-project";

  const css = document.createElement("style");
  css.textContent = `#imp{position:fixed;inset:0;z-index:9999;display:grid;place-items:center;padding:16px;background:rgba(0,0,0,.55);backdrop-filter:blur(3px)}
#imp .box{width:min(560px,100%);max-height:100%;overflow:auto;background:var(--t-bg,#0b1622);color:var(--ink,#e6f1ff);border:1px solid var(--line,#2a3a4a);
  border-radius:14px;padding:18px;box-shadow:0 20px 60px rgba(0,0,0,.4);font:15px/1.45 system-ui,sans-serif}
#imp h2{margin:0 0 4px;font-size:18px}#imp p{margin:0 0 12px;color:var(--muted,#8aa)}
#imp label{display:block;margin:10px 0 4px;font-size:13px;color:var(--muted,#8aa)}
#imp input,#imp textarea,#imp select{width:100%;box-sizing:border-box;padding:10px;border-radius:9px;border:1px solid var(--line,#2a3a4a);
  background:rgba(127,127,127,.08);color:inherit;font:inherit}
#imp textarea{min-height:110px;resize:vertical}
#imp .acts{display:flex;gap:8px;justify-content:flex-end;margin-top:14px}#imp .acts button{padding:9px 16px;font:inherit;border-radius:9px;cursor:pointer}`;
  document.head.appendChild(css);

  function open(projects) {
    const last = localStorage.getItem(LAST);
    const opts = projects.map(p => `<option${p === last ? " selected" : ""}>${esc(p)}</option>`).join("");
    const el = document.createElement("div");
    el.id = "imp";
    el.innerHTML = `<form class="box"><h2>Задача з Голови</h2><p>Перевірте текст і оберіть проєкт. Задача стане в «Зробити»; агентів запускаєте, як завжди, кнопкою «▶ Агентами».</p>
      <label>Проєкт</label>${projects.length ? `<select name="project" required>${opts}</select>` : `<p>Немає проєктів, куди можна додати задачу: додайте теку в «Проєкти».</p>`}
      <label>Назва</label><input name="title" maxlength="200" required value="${esc(title)}">
      <label>Опис</label><textarea name="body">${esc(body)}</textarea>
      <div class="acts"><button type="button" data-x>Скасувати</button><button class="primary"${projects.length ? "" : " disabled"}>Додати в «Зробити»</button></div></form>`;
    document.body.appendChild(el);
    const f = el.querySelector("form");
    el.querySelector("[data-x]").onclick = () => el.remove();
    el.addEventListener("click", e => { if (e.target === el) el.remove(); });
    f.onsubmit = async e => {
      e.preventDefault();
      const F = f.elements, project = F.project.value;
      let r;
      try { r = await post("/api/tasks", {action: "add", project, title: F.namedItem("title").value, body: F.namedItem("body").value}); }
      catch (x) { r = {error: "дошка не відповідає"}; }
      if (r.error) return toast(r.error);
      localStorage.setItem(LAST, project);
      el.remove();
      window.S.project = project; render();
      toast(`Задачу #${r.id} додано в «${project}»`);
    };
    setTimeout(() => f.elements.namedItem("title").focus(), 30);
  }

  // Проєкти приходять з першим /api/board — чекаємо до 10 с.
  let tries = 0;
  (function wait() {
    if (window.S && Array.isArray(window.S.taskProjects) && (window.S.taskProjects.length || window.S.build)) return open(window.S.taskProjects);
    if (++tries > 100) return open([]);
    setTimeout(wait, 100);
  })();
  return {text};
})();
