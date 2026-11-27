// Колонка «Задачі»: список задач вибраного проєкту (або всіх), додавання, вибір і запуск.
window.Tasks = (() => {
  const ICON = {draft: "✎", todo: "☐", running: "◐", review: "◎", conflict: "⚠", done: "☑", cancelled: "✕"};
  const ORDER = ["review", "conflict", "running", "todo", "draft", "done", "cancelled"];
  const picked = new Set();
  const drafts = {};  // незбережені правки відкритих задач: id → {title, body, comment}
  let open = null, armed = null, returning = null, busy = false;  // armed: «delete:id» / «cancel:id» чекає другого кліку; returning: задача з полем коментаря
  const narrow = () => matchMedia("(max-width:900px)").matches;
  const stored = () => { try { return localStorage.getItem("tasksCollapsed"); } catch (e) { return null; } };
  const collapsed = () => narrow() && (stored() ?? "1") === "1";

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
    const d = drafts[t.id] || {};
    const sure = (act, text, ask) => btn(act, armed === `${act}:${t.id}` ? ask : text, armed === `${act}:${t.id}` ? "danger" : "");
    const del = text => sure("delete", text, "Точно видалити?"), cancel = () => sure("cancel", "Скасувати", "Точно скасувати? Невідстежувані й ігноровані файли worktree (.env тощо) буде видалено");
    const btn = (act, text, cls = "") => `<button class="${cls}" data-tact="${act}" data-id="${t.id}">${text}</button>`;
    const acts = {
      draft: btn("confirm", "Підтвердити", "primary") + del("✕"),
      todo: del("Видалити"),
      running: (card ? btn("card", "Картка агента", "primary") : "") + cancel(),
      review: btn("accept", "Прийняти", "primary") + btn("return", returning === t.id ? "Надіслати агенту" : "Повернути з коментарем") + btn("editor", "VS Code") + btn("card", "Картка") + cancel(),
      conflict: btn("fix", "Попросити агента виправити", "primary") + btn("card", "Картка") + cancel(),
      done: "", cancelled: btn("restore", "↩ Повернути в список", "primary") + del("Видалити"),
    }[t.state];
    const editable = ["draft", "todo"].includes(t.state);
    return `<div class="td">
      ${editable ? `<input class="te-title" value="${esc(d.title ?? t.title)}" maxlength="300"><textarea class="te-body" rows="4" placeholder="Опис: що зробити, як перевірити">${esc(d.body ?? t.body)}</textarea>${btn("save", "Зберегти")}${moveTo(t)}`
                 : (t.body ? `<div class="md">${md(t.body)}</div>` : "")}
      ${t.report ? `<h3>Звіт агента</h3><div class="md">${md(t.report)}</div>` : ""}
      ${returning === t.id && t.state === "review" ? `<textarea class="te-comment te-body" rows="3" placeholder="Що виправити">${esc(d.comment ?? "")}</textarea>` : ""}
      ${t.error ? `<p class="warn">⚠️ ${esc(t.error)}</p>` : ""}
      ${t.branch ? `<div class="raw">${esc(t.branch)}</div>` : ""}
      <div class="tacts">${acts}</div></div>`;
  }

  // Перенесення в інший проєкт: лише задача, яку ще не запускали.
  function moveTo(t) {
    const other = (window.S.taskProjects || []).filter(p => p !== t.project);
    if (!other.length) return "";
    return `<div class="tmove"><select class="te-move" title="Інший проєкт">${other.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join("")}</select><button data-tact="move" data-id="${t.id}">→ Перенести в проєкт</button></div>`;
  }

  function html(S) {
    const all = S.tasks || [];
    const list = S.project ? all.filter(t => t.project === S.project) : all;
    const groups = S.project ? [S.project] : [...new Set(list.map(t => t.project))];
    const todo = [...picked].filter(id => all.some(t => t.id === id && t.state === "todo")).length;
    const drafted = list.filter(t => t.state === "draft").length;
    const fold = collapsed();
    const head = `<h2 data-ttoggle="1" style="${narrow() ? "cursor:pointer" : ""}">${narrow() ? (fold ? "▸ " : "▾ ") : ""}Задачі${S.project ? " · " + esc(S.project) : ""}${fold && list.length ? ` (${list.length})` : ""}</h2>`;
    if (fold) return head;
    return `${head}
      ${S.project ? `<div class="tadd"><button class="primary" data-tact="compose" title="Відкриє Claude: продиктуйте задачу, він її розпише й додасть у список">＋ Нова задача</button></div>`
                  : `<p class="raw">Виберіть проєкт угорі, щоб додати задачу.</p>`}
      ${groups.map(g => `${S.project ? "" : `<h3>${esc(g)}</h3>`}${rows(list.filter(t => t.project === g), S.cards)}`).join("") || `<p class="raw">Задач поки немає.</p>`}
      ${drafted >= 2 ? `<div class="trun"><button data-tact="confirm-all">Підтвердити всі (${drafted})</button></div>` : ""}
      ${todo ? `<div class="trun"><button class="primary" data-tact="run" data-mode="agent">▶ Агентами (${todo})</button></div>` : ""}`;
  }

  async function act(a, el, S) {
    const id = +el.dataset.id;
    if (a === "compose") return compose(S, el.dataset.project || S.project || S.cards.find(c => c.id === S.sel)?.project);
    if (a === "save") {
      const box = el.closest(".task");
      const r = await post("/api/tasks", {action: "edit", id, title: box.querySelector(".te-title").value, body: box.querySelector(".te-body").value});
      if (!r.error) delete drafts[id];
      return r.error ? toast(r.error) : toast("Збережено");
    }
    if (a === "move") {
      const project = el.closest(".task").querySelector(".te-move").value;
      const r = await post("/api/tasks", {action: "move", id, project});
      if (r.error) return toast(r.error);
      open = null;
      return toast(`Перенесено в «${project}»`);
    }
    if (a === "confirm-all") {
      for (const t of S.tasks.filter(t => t.state === "draft" && (!S.project || t.project === S.project))) {
        const r = await post("/api/tasks", {action: "confirm", id: t.id});
        if (r.error) return toast(r.error);
      }
      return;
    }
    if ((a === "delete" || a === "cancel") && armed !== `${a}:${id}`) { armed = `${a}:${id}`; return render(); }
    if (a === "confirm" || a === "delete") {
      armed = null;
      const r = await post("/api/tasks", {action: a, id});
      return r.error && toast(r.error);
    }
    if (a === "card") {
      const t = S.tasks.find(x => x.id === id);
      S.view = null; S.sel = t.session_id; S.tab = "term"; history.replaceState(null, "", "#" + t.session_id); return render();
    }
    armed = null;
    if (a === "run") {
      const ids = [...picked].filter(x => S.tasks.some(t => t.id === x && t.state === "todo"));
      const r = await post("/api/tasks/run", {ids, mode: el.dataset.mode});
      if (r.error) return toast(r.error);
      r.started.forEach(x => picked.delete(x));
      const failed = Object.entries(r.errors || {});
      toast(`Запущено: ${r.started.length}` + (failed.length ? ` · не запущено ${failed.length}: ${failed[0][1]}` : ""));
      if (failed.some(([, e]) => e.includes("терміналів"))) window.showTerminals?.();
      return render();
    }
    if (a === "return") {
      if (returning !== id) {
        returning = id; render();
        return document.querySelector(`.task[data-task="${id}"] .te-comment`)?.focus();
      }
      const r = await post("/api/tasks/return", {id, text: drafts[id]?.comment || ""});
      if (!r.error) { returning = null; delete drafts[id]; }
      return toast(r.error || "Повернуто агенту");
    }
    if (a === "editor") {
      const t = S.tasks.find(x => x.id === id);
      const r = await post("/api/editor", {path: t.worktree || t.root});
      return toast(r.ok ? "Відкриваю у VS Code" : r.error || "Не вдалося");
    }
    const labels = {accept: "Прийнято", fix: "Агента попрошено виправити", cancel: "Скасовано", restore: "Задача знову в списку «Зробити»"};
    const r = await post("/api/tasks/" + a, {id});
    toast(r.error || (r.result === "conflict" ? "⚠ Конфлікт злиття: попросіть агента виправити" : labels[a]));
    render();
  }

  document.addEventListener("click", e => {
    if (e.target.closest("#tasks")) {
      const hd = e.target.closest("[data-ttoggle]");
      if (hd && narrow()) { try { localStorage.setItem("tasksCollapsed", collapsed() ? "0" : "1"); } catch (x) {} return render(); }
      const keep = e.target.closest('[data-tact="delete"],[data-tact="cancel"]');
      if (armed !== null && !keep) { armed = null; render(); }
    }
    const pick = e.target.closest("[data-pick]");
    if (pick) { pick.checked ? picked.add(+pick.dataset.pick) : picked.delete(+pick.dataset.pick); return render(); }
    const b = e.target.closest("[data-tact]");
    if (b) return act(b.dataset.tact, b, window.S);
    const row = e.target.closest(".task .tt");
    if (row) { const id = +row.closest(".task").dataset.task; open = open === id ? null : id; render(); }
  });
  document.addEventListener("input", e => {
    const box = e.target.closest?.(".task");
    const k = ["te-comment", "te-title", "te-body"].find(c => e.target.classList.contains(c));
    if (box && k) (drafts[+box.dataset.task] ||= {})[k.slice(3)] = e.target.value;
  });
  // «＋ Нова задача»: Claude у корені проєкту в панелі з терміналом; диктуєте — він розписує й додає задачу сам.
  async function compose(S, project) {
    if (!project) return toast("Виберіть проєкт угорі або відкрийте картку проєкту");
    if (busy) return;
    busy = true;
    let r;
    try { r = await post("/api/tasks/compose", {project}); } catch (e) { r = {error: "дошка не відповідає"}; }
    finally { busy = false; }
    if (r.full) window.showTerminals?.();
    if (!r.id) return toast(r.error || "Не вдалося відкрити Claude");
    const icon = (S.cards.find(c => c.project === r.project) || {}).project_icon || "✎";
    S.fresh = {id: r.id, fresh: true, term: true, name: composeName(r.project), project: r.project, icon, cwd: r.root};
    S.view = null; S.sel = r.id; S.tab = "term";
    try { sessionStorage.setItem("agent-board-tab", "term"); } catch (e) {}
    history.replaceState(null, "", "#" + r.id); render();
  }
  const composeName = project => "✎ Створення задачі · " + project;
  // Відмальовує колонку, не гублячи фокус, текст і виділення в полях (дошка оновлюється на кожну подію).
  function mount(S) {
    const root = document.getElementById("tasks"), el = document.activeElement;
    let sel = null;
    if (el && root.contains(el) && /^(INPUT|TEXTAREA)$/.test(el.tagName) && el.type !== "checkbox") {
      const box = el.closest(".task"), cls = [...el.classList].find(c => c.startsWith("te-"));
      sel = {q: el.id ? "#" + el.id : box && cls ? `.task[data-task="${box.dataset.task}"] .${cls}` : null, v: el.value, a: el.selectionStart, b: el.selectionEnd};
    }
    setHtml("tasks", html(S));
    if (!sel?.q) return;
    const n = root.querySelector(sel.q);
    if (!n || n === document.activeElement) return;
    n.value = sel.v; n.focus();
    try { n.setSelectionRange(sel.a, sel.b); } catch (x) {}
  }
  try { matchMedia("(max-width:900px)").addEventListener("change", () => render()); } catch (e) {}
  return {html, picked, mount, composeName};
})();
