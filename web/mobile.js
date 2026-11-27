// Телефон: меню ☰ у заголовку, панель картки на весь екран зі смугою «← назва Звіт|Термінал ⋯»,
// жести (свайп убік по картці — інша вкладка, на «Звіті» вправо — назад), ряд клавіш над полем термінала.
// На комп'ютері (PHONE не збігається) нічого з цього не видно: стилі — лише в mobile.css під тими самими умовами.
window.Mobile = (() => {
  const $ = id => document.getElementById(id);
  const body = document.body, panel = $("panel");
  const bar = document.createElement("div"), more = document.createElement("div"), keys = document.createElement("div");
  bar.id = "m-bar"; more.id = "m-more"; keys.id = "m-keys";
  more.innerHTML = `<div id="m-more-x" class="m-x"></div>`;
  panel.prepend(bar, more);
  $("term-bar").prepend(keys);
  // Плашка-ручка над нижньою панеллю термінала: свайп угору — відкрити, вниз — сховати, дотик — перемкнути.
  const grip = document.createElement("div");
  grip.id = "m-grip";
  grip.setAttribute("role", "button");
  grip.setAttribute("aria-controls", "term-bar");
  grip.innerHTML = `<i></i>`;
  $("term-bar").before(grip);
  // Фільтр проєктів: на телефоні замість стрічки чипів — кнопка з вибраним проєктом і випадний список.
  const proj = document.createElement("div");
  proj.id = "m-proj";
  proj.innerHTML = `<button type="button" id="m-proj-btn" aria-haspopup="listbox" aria-expanded="false"></button><div id="m-proj-list" role="listbox" aria-label="Проєкт"></div>`;
  $("chips").after(proj);

  // ---------- ряд клавіш, яких бракує клавіатурі телефона ----------
  // Зліва направо — за тим, як часто їх тиснуть: Enter і Esc найчастіше, далі вибір у меню Claude.
  const KEYS = [["Enter", "\r"], ["Esc", "\x1b"], ["↑", "\x1b[A"], ["↓", "\x1b[B"], ["⇧Tab", "\x1b[Z"], ["Tab", "\t"], ["←", "\x1b[D"], ["→", "\x1b[C"],
    ["1", "1"], ["2", "2"], ["3", "3"], ["y", "y"], ["n", "n"], ["^C", "\x03", "Ctrl+C — перервати"], ["PgUp", "\x1b[5~"], ["PgDn", "\x1b[6~"]];
  keys.innerHTML = KEYS.map(([label, , title], i) => `<button type="button" tabindex="-1" data-key="${i}"${title ? ` title="${title}" aria-label="${title}"` : ""}>${label}</button>`).join("");
  // Не забираємо фокус: інакше клавіатура телефона сховається або, навпаки, відкриється.
  for (const t of ["pointerdown", "mousedown"]) keys.addEventListener(t, e => { if (e.target.closest("[data-key]")) e.preventDefault(); });
  keys.addEventListener("click", e => { const b = e.target.closest("[data-key]"); if (b && window.Term) Term.press(KEYS[+b.dataset.key][1]); });

  // ---------- нижня панель термінала (клавіші, поле, диктування) згортається ----------
  // Типово закрита: термінал на весь екран, плашку видно завжди.
  function setBar(on) {
    body.classList.toggle("m-bar-open", on);
    grip.setAttribute("aria-expanded", String(on));
    grip.title = on ? "Сховати панель введення (свайп униз)" : "Показати панель введення (свайп угору)";
    grip.setAttribute("aria-label", grip.title);
    if (!on && $("term-bar").contains(document.activeElement)) document.activeElement.blur();  // закрити й клавіатуру телефона
  }
  setBar(false);
  const SWIPE = 20;
  let gy = null;
  grip.addEventListener("touchstart", e => { gy = e.touches.length === 1 ? e.touches[0].clientY : null; }, {passive: true});
  grip.addEventListener("touchmove", e => { if (gy !== null) e.preventDefault(); }, {passive: false});  // сторінка не гортається й не оновлюється
  grip.addEventListener("touchend", e => {
    if (gy === null) return;
    const dy = e.changedTouches[0].clientY - gy;
    gy = null;
    e.preventDefault();  // без «кліку» після дотику
    const open = body.classList.contains("m-bar-open");
    setBar(dy < -SWIPE ? true : dy > SWIPE ? false : !open);
  }, {passive: false});
  grip.addEventListener("touchcancel", () => { gy = null; }, {passive: true});
  grip.addEventListener("click", () => setBar(!body.classList.contains("m-bar-open")));  // миша, стилус, клавіатура

  // ---------- випадний список проєктів ----------
  // Пункти мають клас .chip і data-p, як чипи: вибір іде тим самим обробником у index.html і фільтрує так само.
  let listPushed = false, listPopping = false;
  function projList() {
    const chips = [...document.querySelectorAll("#chips .chip")];
    const parse = b => { const m = b.textContent.match(/^(.*?)\s(\d+)$/); return m ? [m[1], m[2]] : [b.textContent, ""]; };
    const on = chips.find(b => b.classList.contains("on")) || chips[0];
    const [label, count] = on ? parse(on) : ["Усі", ""];
    setHtml("m-proj-btn", `<span class="m-pl">${esc(label)}</span>${count ? `<span class="m-pc">${count}</span>` : ""}<span class="m-pv">▾</span>`);
    setHtml("m-proj-list", chips.map(b => {
      const [l, n] = parse(b), sel = b.classList.contains("on");
      return `<button type="button" role="option" aria-selected="${sel}" class="chip m-opt${sel ? " on" : ""}" data-p="${esc(b.dataset.p)}">`
        + `<span class="m-pl">${esc(l)}</span>${n ? `<span class="m-pc">${n}</span>` : ""}<span class="m-ck">${sel ? "✓" : ""}</span></button>`;
    }).join(""));
  }
  function setProj(open) {
    if (open === body.classList.contains("m-proj-open")) return;
    body.classList.toggle("m-proj-open", open);
    $("m-proj-btn").setAttribute("aria-expanded", String(open));
    if (open) {
      projList();
      $("m-proj-list").querySelector(".on")?.scrollIntoView({block: "nearest"});
      if (!listPushed) { history.pushState({mobileList: 1}, "", location.href); listPushed = true; }  // «назад» телефона закриває список
    } else if (listPushed) { listPushed = false; listPopping = true; history.back(); }
  }
  addEventListener("popstate", () => {
    if (listPopping) { listPopping = false; return; }
    if (listPushed) { listPushed = false; body.classList.remove("m-proj-open"); $("m-proj-btn").setAttribute("aria-expanded", "false"); }
  });
  document.addEventListener("click", e => {
    if (e.target.closest("#m-proj-btn")) { setProj(!body.classList.contains("m-proj-open")); return; }
    if (!body.classList.contains("m-proj-open")) return;
    if (e.target.closest("#m-proj-list .m-opt")) { setProj(false); return; }  // далі вибір обробить index.html
    if (!e.target.closest("#m-proj-list")) { setProj(false); e.preventDefault(); e.stopImmediatePropagation(); }  // дотик поза списком лише закриває
  }, true);

  // ---------- меню ☰ і «⋯» ----------
  const setMenu = on => body.classList.toggle("m-menu-open", on);
  const setMore = on => body.classList.toggle("m-more-open", on);
  $("m-menu").addEventListener("click", () => setMenu(!body.classList.contains("m-menu-open")));
  $("m-find").addEventListener("click", () => { setMenu(false); scrollTo({top: 0}); $("q").focus(); });
  // Дотик поза відкритим меню лише закриває його і не натискає нічого під ним.
  document.addEventListener("click", e => {
    const t = e.target;
    if (body.classList.contains("m-menu-open")) {
      if (!t.closest("#hdr-tools, #m-menu")) { setMenu(false); e.preventDefault(); e.stopImmediatePropagation(); return; }
      if (t.closest("#hdr-tools button") && !t.closest(".fz")) setMenu(false);  // дію вибрано; шрифт можна тиснути кілька разів
    }
    if (body.classList.contains("m-more-open")) {
      if (!t.closest("#m-more, #m-bar .m-dots")) { setMore(false); e.preventDefault(); e.stopImmediatePropagation(); return; }
      if (t.closest("#m-more button") && !t.closest(".fz")) setMore(false);
    }
    if (t.closest("#m-bar .m-dots")) setMore(!body.classList.contains("m-more-open"));
  }, true);
  document.addEventListener("keydown", e => { if (e.key === "Escape") { setMenu(false); setMore(false); setProj(false); } });

  // ---------- панель ----------
  let shown = null, pushed = false, popping = false;
  const current = S => S.cards.find(x => x.id === S.sel) || (S.fresh?.id === S.sel ? S.fresh : null);
  function render(S) {
    const phone = PHONE.matches, c = current(S), open = !!c || S.view === "projects" || S.view === "new";
    if (phone) projList();
    if (!phone || open) setProj(false);
    body.classList.toggle("m-card", !!c);
    if (!c) setMore(false);
    // Дії картки живуть у меню «⋯» на телефоні й над вкладками на комп'ютері.
    const actions = $("panel-actions");
    if (phone && actions.parentNode !== more) more.prepend(actions);
    if (!phone && actions.parentNode !== panel) bar.after(actions);
    if (c) {
      const term = S.tab === "term" || !!c.fresh, k = term ? "term" : "panel";
      const name = S.composers?.[c.id] && window.Tasks ? Tasks.composeName(c.project) : c.name || c.project;
      setHtml("m-bar", `<button class="m-back" data-act="close" aria-label="Назад" title="Назад">←</button>
        <span class="m-ttl">${esc(c.project_icon || c.icon)} ${esc(name)}</span>
        <span class="m-seg"><button class="${term ? "" : "on"}" data-tab="report" ${c.fresh ? "disabled" : ""}>Звіт</button><button class="${term ? "on" : ""}" data-tab="term">Термінал${c.term ? " ●" : ""}</button></span>
        <button class="m-dots" aria-label="Ще дії" title="Ще дії">⋯</button>`);
      setHtml("m-more-x", `<button data-act="new" data-project="${esc(c.project)}">＋ Новий чат у «${esc(c.project)}»</button>
        <button data-tact="compose" data-project="${esc(c.project)}">✎ Задача</button>
        <button data-act="editor" ${c.fresh ? `data-path="${esc(c.cwd)}"` : `data-id="${esc(c.id)}"`}>&lt;/&gt; VS Code</button>
        <span class="fz" data-label="${term ? "Шрифт термінала" : "Шрифт звіту"}"><button data-act="font" data-k="${k}" data-d="-1">A−</button><button data-act="font" data-k="${k}" data-d="1">A+</button></span>`);
    }
    // Кнопка «назад» телефона закриває панель, а не йде зі сторінки.
    if (phone && open && !pushed) { history.pushState({mobilePanel: 1}, "", location.href); pushed = true; }
    if (!open && pushed && !popping) { pushed = false; popping = true; history.back(); }
    shown = open;
  }
  addEventListener("popstate", () => {
    if (popping) { popping = false; history.replaceState(null, "", location.pathname); return; }
    if (!pushed) return;
    pushed = false;
    if (shown) { S.sel = null; S.view = null; S.pjEdit = null; setMore(false); history.replaceState(null, "", location.pathname); window.render(); }
  });

  // ---------- жести ----------
  const EDGE = 24, MIN = 60;
  let g = null;
  // Картка: свайп убік будь-де в панелі (і в терміналі) — інша вкладка; на «Звіті» свайп вправо — закрити.
  // Блоки, що самі гортаються вбік (код, таблиці, поля), лишаються своїм пальцям; від краю екрана — завжди жест.
  document.addEventListener("touchstart", e => {
    g = null;
    if (e.touches.length !== 1 || !PHONE.matches) return;
    const t = e.touches[0], el = e.target;
    const wide = el.closest?.("pre, table, .tbl, code");
    const own = el.closest?.("input, textarea, select, #m-keys, #m-more, #hdr-tools, #m-grip") || (wide && wide.scrollWidth > wide.clientWidth + 1);
    g = {x: t.clientX, y: t.clientY, edge: t.clientX <= EDGE, own: !!own, inPanel: !!el.closest?.("#panel")};
  }, {passive: true});
  document.addEventListener("touchend", e => {
    const s = g; g = null;
    if (!s || e.changedTouches.length !== 1) return;
    const t = e.changedTouches[0], dx = t.clientX - s.x, dy = t.clientY - s.y;
    if (Math.abs(dx) < MIN || Math.abs(dx) <= 2 * Math.abs(dy)) return;
    if (body.classList.contains("m-menu-open") || body.classList.contains("m-more-open")) return;
    if (!panel.classList.contains("open") || (s.own && !s.edge)) return;
    if (!body.classList.contains("m-card")) return s.edge && dx > 0 ? back() : undefined;  // «Проєкти», «Новий чат»
    if (!s.inPanel && !s.edge) return;
    if (body.classList.contains("tab-term")) return dx > 0 ? tab("report") : undefined;
    return dx > 0 ? back() : tab("term");
  }, {passive: true});
  document.addEventListener("touchcancel", () => { g = null; }, {passive: true});
  const click = sel => { const b = document.querySelector(sel); if (b && !b.disabled) b.click(); return !!b; };
  const back = () => click(body.classList.contains("m-card") ? "#m-bar [data-act=close]" : "#panel-body .top [data-act=close]");
  const tab = name => click(`#m-bar [data-tab=${name}]`);

  // ---------- висота під клавіатуру ----------
  // Клавіатура телефона зменшує видиму частину сторінки: панель тримаємо в ній, щоб поле введення лишалось над клавіатурою.
  const vv = window.visualViewport, root = document.documentElement.style;
  function fitViewport() {
    if (!vv || !PHONE.matches || vv.scale > 1.01) { root.removeProperty("--vvh"); root.removeProperty("--vvt"); return; }
    root.setProperty("--vvh", Math.round(vv.height) + "px");
    root.setProperty("--vvt", Math.round(vv.offsetTop) + "px");
  }
  vv?.addEventListener("resize", fitViewport);
  vv?.addEventListener("scroll", fitViewport);
  addEventListener("orientationchange", () => setTimeout(fitViewport, 300));
  try { PHONE.addEventListener("change", () => { setMenu(false); setMore(false); fitViewport(); window.render(); }); } catch (e) {}
  // Довга підказка про Shift+Enter телефону ні до чого
  const text = $("term-text"), hint = text.placeholder;
  const placeholder = () => { text.placeholder = PHONE.matches ? "Повідомлення для Claude…" : hint; };
  try { PHONE.addEventListener("change", placeholder); } catch (e) {}
  placeholder(); fitViewport();
  return {render, setBar};
})();
render();
