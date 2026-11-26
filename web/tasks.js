// Колонка «Задачі»: список задач вибраного проєкту (або всіх), додавання, вибір і запуск.
window.Tasks = (() => {
  const ICON = {draft: "✎", todo: "☐", running: "◐", review: "◎", conflict: "⚠", done: "☑", cancelled: "✕"};
  const ORDER = ["review", "conflict", "running", "todo", "draft", "done", "cancelled"];
  const picked = new Set();
  let open = null, folders = [];

  function rows(list, cards) {
    return list.sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || a.id - b.id).map(t => {
      const card = t.session_id ? cards.find(c => c.id === t.session_id) : null;
      const stopped = t.state === "running" && card && !card.live_status && !card.term;
      return `<div class="task ${t.state}${open === t.id ? " open" : ""}" data-task="${t.id}">
        ${t.state === "todo" ? `<input type="checkbox" data-pick="${t.id}" ${picked.has(t.id) ? "checked" : ""}>` : `<span class="ti">${ICON[t.state]}</span>`}
        <span class="tt">${esc(t.title)}</span>${stopped ? `<span class="tw" title="Розмова агента закрилась без звіту">агент зупинився</span>` : ""}
        ${open === t.id ? detail(t, card) : ""}</div>`;
    }).join("");
  }

  function detail(t, card) {
    const btn = (act, text, cls = "") => `<button class="${cls}" data-tact="${act}" data-id="${t.id}">${text}</button>`;
    const acts = {
      draft: btn("confirm", "Підтвердити", "primary") + btn("delete", "✕"),
      todo: btn("delete", "Видалити"),
      running: (card ? btn("card", "Картка агента", "primary") : "") + btn("cancel", "Скасувати"),
      review: btn("accept", "Прийняти", "primary") + btn("return", "Повернути з коментарем") + btn("editor", "VS Code") + btn("card", "Картка") + btn("cancel", "Скасувати"),
      conflict: btn("fix", "Попросити агента виправити", "primary") + btn("card", "Картка") + btn("cancel", "Скасувати"),
      done: "", cancelled: btn("delete", "Видалити"),
    }[t.state];
    const editable = ["draft", "todo"].includes(t.state);
    return `<div class="td">
      ${editable ? `<input class="te-title" value="${esc(t.title)}" maxlength="300"><textarea class="te-body" rows="4" placeholder="Опис: що зробити, як перевірити">${esc(t.body)}</textarea>${btn("save", "Зберегти")}`
                 : (t.body ? `<div class="md">${md(t.body)}</div>` : "")}
      ${t.report ? `<h3>Звіт агента</h3><div class="md">${md(t.report)}</div>` : ""}
      ${t.error ? `<p class="warn">⚠️ ${esc(t.error)}</p>` : ""}
      ${t.branch ? `<div class="raw">${esc(t.branch)}</div>` : ""}
      <div class="tacts">${acts}</div></div>`;
  }

  function html(S) {
    const all = S.tasks || [];
    const list = S.project ? all.filter(t => t.project === S.project) : all;
    const groups = S.project ? [S.project] : [...new Set(list.map(t => t.project))];
    const todo = [...picked].filter(id => all.some(t => t.id === id && t.state === "todo")).length;
    const root = folders.find(f => f.project === S.project)?.path || "";
    return `<h2>Задачі${S.project ? " · " + esc(S.project) : ""}</h2>
      ${S.project ? `<div class="tadd"><input id="task-new" placeholder="＋ задача…  (Enter)" maxlength="300" data-root="${esc(root)}"></div>`
                  : `<p class="raw">Виберіть проєкт угорі, щоб додати задачу.</p>`}
      ${groups.map(g => `${S.project ? "" : `<h3>${esc(g)}</h3>`}${rows(list.filter(t => t.project === g), S.cards)}`).join("") || `<p class="raw">Задач поки немає.</p>`}
      ${todo ? `<div class="trun"><button class="primary" data-tact="run" data-mode="agent">▶ Агентами (${todo})</button></div>` : ""}`;
  }

  async function act(a, el, S) {
    const id = +el.dataset.id;
    if (a === "save") {
      const box = el.closest(".task");
      const r = await post("/api/tasks", {action: "edit", id, title: box.querySelector(".te-title").value, body: box.querySelector(".te-body").value});
      return r.error ? toast(r.error) : toast("Збережено");
    }
    if (a === "confirm" || a === "delete") {
      const r = await post("/api/tasks", {action: a, id});
      return r.error && toast(r.error);
    }
    if (a === "card") {
      const t = S.tasks.find(x => x.id === id);
      S.view = null; S.sel = t.session_id; S.tab = "term"; history.replaceState(null, "", "#" + t.session_id); return render();
    }
    return window.TaskActions?.(a, id, el);  // запуск і перевірка — Task 9
  }

  document.addEventListener("click", e => {
    const pick = e.target.closest("[data-pick]");
    if (pick) { pick.checked ? picked.add(+pick.dataset.pick) : picked.delete(+pick.dataset.pick); return render(); }
    const b = e.target.closest("[data-tact]");
    if (b) return act(b.dataset.tact, b, window.S);
    const row = e.target.closest(".task .tt");
    if (row) { const id = +row.closest(".task").dataset.task; open = open === id ? null : id; render(); }
  });
  document.addEventListener("keydown", async e => {
    if (e.key !== "Enter" || e.target.id !== "task-new" || !e.target.value.trim()) return;
    const r = await post("/api/tasks", {action: "add", root: e.target.dataset.root, title: e.target.value});
    if (r.error) return toast(r.error);
    e.target.value = "";
  });
  async function loadFolders() {
    try { folders = (await (await fetch("/api/folders")).json()).folders || []; } catch (e) {}
  }
  loadFolders();
  return {html, picked, loadFolders};
})();
