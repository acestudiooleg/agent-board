// «Вольєр» над дошкою: кожна жива (чи щойно завершена) сесія — свій кіт, поза показує стан.
// Вигляд кота детерміновано виводиться з id сесії: та сама розмова — завжди той самий кіт.
window.Cats = (() => {
  const COATS = {
    "рудий":      {fur: "#e8894a", dark: "#b65a1f", eye: "#8fd16a"},
    "сірий":      {fur: "#8e9bb5", dark: "#5d6884", eye: "#f3c04a"},
    "чорний":     {fur: "#33343d", dark: "#1c1d23", eye: "#f3c04a"},
    "білий":      {fur: "#f2efe8", dark: "#c9c2b4", eye: "#7fc3ff"},
    "кремовий":   {fur: "#efd2a4", dark: "#c9a26a", eye: "#7fc3ff"},
    "димчастий":  {fur: "#6b6f7d", dark: "#474a55", eye: "#8fd16a"},
    "шоколадний": {fur: "#7b4a32", dark: "#53301f", eye: "#f3c04a"},
  };
  const PATTERNS = ["none", "stripes", "spots", "socks"];
  const ACCESSORIES = ["none", "scarf", "glasses", "headphones", "bow", "hat"];
  const NAMES = ["Мурчик", "Пушок", "Барсик", "Плямка", "Тінь", "Персик", "Рижик", "Сніжок", "Вуглик", "Масик",
    "Котя", "Муся", "Буся", "Лапка", "Фунтик", "Тигрик", "Кекс", "Ґудзик", "Бублик", "Пончик",
    "Шпрот", "Зефір", "Ірис", "Мокко", "Перчик", "Хвостик", "Боцман", "Кузя", "Шуша", "Мікі",
    "Сірко", "Дуся", "Тимко", "Ласка", "Пиріжок", "Компот"];

  // FNV-1a, 32 біти: стабільний між запусками й браузерами.
  function hash(s) {
    let h = 0x811c9dc5;
    for (const ch of String(s)) { h ^= ch.codePointAt(0); h = Math.imul(h, 0x01000193) >>> 0; }
    return h >>> 0;
  }
  const pick = (list, id, salt) => list[hash(salt + ":" + id) % list.length];

  function catLook(id) {
    return {
      coat: pick(Object.keys(COATS), id, "coat"),
      pattern: pick(PATTERNS, id, "pattern"),
      accessory: pick(ACCESSORIES, id, "acc"),
      name: pick(NAMES, id, "name"),
    };
  }

  const PARTY_S = 180, DOZE_S = 300;  // скільки святкує після ходу; скільки засинає, перш ніж зникнути
  const RANK = {alert: 1, typing: 2, party: 3, watch: 3, yarn: 4, groom: 5, doze: 6};
  const ASLEEP = ["done", "sleeping", "snoozed"];

  function catMood(c, now) {
    const age = now - (c.last_activity || 0);
    if (c.live_status === "waiting") return "alert";        // питання чи дозвіл — найтерміновіше
    if (c.state === "working") return "typing";
    if (c.state === "waiting") return age < PARTY_S ? "party" : "watch";
    if (c.state === "waiting_bg") return "yarn";
    if (c.state === "idle_live") return "groom";
    if (ASLEEP.includes(c.state) && age < DOZE_S) return "doze";
    return "hidden";
  }

  function orderCats(cards, now) {
    const all = cards.map(card => ({card, mood: catMood(card, now)}));
    const shown = all.filter(x => x.mood !== "hidden")
      .sort((a, b) => RANK[a.mood] - RANK[b.mood] || (b.card.last_activity || 0) - (a.card.last_activity || 0));
    // Двоє котів з одним ім'ям у смузі плутають: повтор отримує інше ім'я з того ж списку.
    // Розподіляємо в порядку id, а не смуги, щоб імена не мінялися, коли коти переставляються.
    const used = new Set();
    [...shown].sort((a, b) => (a.card.id < b.card.id ? -1 : 1)).forEach(x => {
      let name = catLook(x.card.id).name;
      for (let k = 1; used.has(name) && k <= NAMES.length * 2; k++) name = pick(NAMES, x.card.id, "name" + k);
      used.add(name); x.name = name;
    });
    return {shown, sleeping: all.length - shown.length};
  }

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const FX = {alert: "❗", party: "💛", doze: "z"};

  // Сидячий кіт: тіло, хвіст, лапки, голова з вухами. Кольори — з забарвлення.
  function sitBody(k, pattern) {
    const feet = pattern === "socks" ? "#fff" : k.fur;
    return `<path d="M40 48 q10 0 8 -12" stroke="${k.fur}" stroke-width="4" stroke-linecap="round" fill="none"/>
      <ellipse cx="28" cy="43" rx="13" ry="10" fill="${k.fur}"/>
      <ellipse cx="22" cy="52" rx="4" ry="2.5" fill="${feet}"/><ellipse cx="34" cy="52" rx="4" ry="2.5" fill="${feet}"/>
      <path d="M14 18 L18 6 L25 16Z M42 18 L38 6 L31 16Z" fill="${k.fur}"/>
      <path d="M16.5 15 L18.5 9.5 L22 14Z M39.5 15 L37.5 9.5 L34 14Z" fill="#f4a6b6" opacity=".8"/>
      <ellipse cx="28" cy="24" rx="15" ry="12" fill="${k.fur}"/>
      ${pattern === "stripes" ? `<path d="M22 13 l1.5 4 M28 12.5 v4.5 M34 13 l-1.5 4 M18 40 h6 M32 40 h6 M19 45 h5 M32 45 h5" stroke="${k.dark}" stroke-width="1.8" stroke-linecap="round" fill="none"/>` : ""}
      ${pattern === "spots" ? `<circle cx="20" cy="42" r="4" fill="${k.dark}"/><circle cx="35" cy="46" r="3.5" fill="${k.dark}"/><circle cx="34" cy="16" r="3.5" fill="${k.dark}"/>` : ""}
      <path d="M26.5 27 h3 l-1.5 1.6Z" fill="#e07a8a"/>
      <path d="M28 28.6 q-1.5 1.8 -3 0.6 M28 28.6 q1.5 1.8 3 0.6" stroke="#111" stroke-width=".9" fill="none"/>`;
  }

  function eyes(k, kind) {
    if (kind === "happy") return `<path d="M19 24 q3 -4 6 0 M31 24 q3 -4 6 0" stroke="#111" stroke-width="2" fill="none" stroke-linecap="round"/>`;
    if (kind === "closed") return `<path d="M19 23 h6 M31 23 h6" stroke="#111" stroke-width="1.6" stroke-linecap="round"/>`;
    const big = kind === "big", r = big ? 3.4 : 2.6, px = big ? 1.8 : 1.1, py = big ? 2.8 : 2.1;
    const one = x => `<circle cx="${x}" cy="23" r="${r}" fill="${k.eye}"/><ellipse cx="${x}" cy="23" rx="${px}" ry="${py}" fill="#111"/><circle cx="${x + 0.9}" cy="22" r=".8" fill="#fff"/>`;
    return `<g class="eyes${kind === "blink" ? " blink" : ""}">${one(22)}${one(34)}</g>`;
  }

  const ACC = {
    none: "",
    scarf: `<path d="M16 33 q12 6 24 0 v4 q-12 6 -24 0Z" fill="#c8642c"/><rect x="34" y="35" width="4" height="9" rx="1" fill="#c8642c"/>`,
    glasses: `<g fill="#ffffff22" stroke="#fff" stroke-width="1.3"><circle cx="22" cy="23" r="4.2"/><circle cx="34" cy="23" r="4.2"/></g><path d="M26.2 23 h3.6" stroke="#fff" stroke-width="1.3"/>`,
    headphones: `<path d="M12 22 q16 -24 32 0" stroke="#43d8ff" stroke-width="2.5" fill="none"/><rect x="9" y="19" width="5" height="8" rx="2" fill="#43d8ff"/><rect x="42" y="19" width="5" height="8" rx="2" fill="#43d8ff"/>`,
    bow: `<path d="M38 10 l-5 -3 v6Z M38 10 l5 -3 v6Z" fill="#ff6fa8"/><circle cx="38" cy="10" r="1.6" fill="#ff6fa8"/>`,
    hat: `<path d="M17 15 q11 -12 22 0Z" fill="#7a6cff"/><circle cx="28" cy="4" r="2.5" fill="#fff"/>`,
  };

  // Що кіт робить у кожному настрої, поверх сидячої пози.
  const PROPS = {
    typing: k => `<rect x="12" y="49" width="32" height="6" rx="2" fill="#9aa4c8"/><path d="M15 51.5 h26" stroke="#5d6884" stroke-dasharray="2 1.5"/>
      <ellipse class="tap" cx="22" cy="49" rx="3.5" ry="2.5" fill="${k.fur}" stroke="${k.dark}" stroke-width=".8"/><ellipse class="tap tap2" cx="34" cy="49" rx="3.5" ry="2.5" fill="${k.fur}" stroke="${k.dark}" stroke-width=".8"/>`,
    alert: k => `<ellipse class="pawup" cx="45" cy="34" rx="3.5" ry="7" fill="${k.fur}" stroke="${k.dark}" stroke-width=".8"/>`,
    yarn: () => `<g class="spin"><circle cx="48" cy="49" r="5" fill="#ff6fa8"/><path d="M44 47 q4 3 8 0 M45 51 q3 -4 6 -1" stroke="#c43f7a" fill="none"/></g>`,
    groom: k => `<ellipse class="lick" cx="31" cy="31" rx="3.5" ry="4.5" fill="${k.fur}" stroke="${k.dark}" stroke-width=".8"/>`,
  };
  const EYES = {alert: "big", typing: "open", party: "happy", watch: "blink", yarn: "open", groom: "closed"};

  function catSvg(look, mood) {
    const k = COATS[look.coat];
    if (mood === "doze") {
      const stripes = look.pattern === "stripes" ? `<path d="M34 34 v5 M40 35 v5 M46 37 v4" stroke="${k.dark}" stroke-width="1.8" stroke-linecap="round"/>` : "";
      const spots = look.pattern === "spots" ? `<circle cx="38" cy="40" r="4" fill="${k.dark}"/>` : "";
      return `<svg viewBox="0 0 56 56" aria-hidden="true"><g class="pose">
        <path d="M46 44 q8 -2 4 -10" stroke="${k.fur}" stroke-width="4" stroke-linecap="round" fill="none"/>
        <ellipse cx="28" cy="42" rx="20" ry="11" fill="${k.fur}"/>
        <path d="M14 36 L16 27 L22 34Z M28 36 L30 27 L35 34Z" fill="${k.fur}"/>${stripes}${spots}
        <path d="M17 39 h5 M27 39 h5" stroke="#111" stroke-width="1.6" stroke-linecap="round"/></g></svg>`;
    }
    const prop = PROPS[mood] ? PROPS[mood](k) : "";
    return `<svg viewBox="0 0 56 56" aria-hidden="true"><g class="pose">${sitBody(k, look.pattern)}${eyes(k, EYES[mood])}${prop}<g class="acc">${ACC[look.accessory]}</g></g></svg>`;
  }

  function catHtml(look, mood, label) {
    const fx = FX[mood] ? `<span class="fx">${FX[mood]}</span>` : "";
    return `${fx}${catSvg(look, mood)}<span class="cn">${esc(look.name)}</span><span class="ct">${esc(label)}</span>`;
  }

  const short = (s, n) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; };

  // Оновлює смугу за ключем id: кота без змін не чіпаємо, інакше CSS-анімація почнеться спочатку.
  // describe(card) — текст підказки (назва, проєкт, що робить).
  function render(el, cards, now, describe) {
    const {shown, sleeping} = orderCats(cards, now);
    const have = new Map([...el.querySelectorAll(".cat")].map(n => [n.dataset.cat, n]));
    const want = new Set(shown.map(x => x.card.id));
    have.forEach((n, id) => { if (!want.has(id)) n.remove(); });
    let prev = null;
    for (const {card, mood, name} of shown) {
      const look = {...catLook(card.id), name}, label = short(card.title || card.name || card.project, 22);
      const tip = `${look.name} · ${describe ? describe(card) : card.title || ""}`;
      const key = [mood, label, tip].join("\n");
      let node = have.get(card.id);
      if (!node) { node = document.createElement("button"); node.type = "button"; node.dataset.cat = card.id; }
      if (node.dataset.key !== key) {
        node.dataset.key = key; node.dataset.mood = mood;
        node.className = "cat m-" + mood; node.title = tip; node.setAttribute("aria-label", tip);
        node.innerHTML = catHtml(look, mood, label);
      }
      const at = prev ? prev.nextSibling : el.firstChild;
      if (at !== node) el.insertBefore(node, at);
      prev = node;
    }
    let basket = el.querySelector(".cat-basket");
    if (sleeping) {
      if (!basket) { basket = document.createElement("span"); basket.className = "cat-basket"; }
      basket.textContent = `😴 ×${sleeping}`;
      basket.title = `Сплять: ${sleeping} — закриті й відкладені розмови`;
      if (el.lastChild !== basket) el.appendChild(basket);
    } else if (basket) basket.remove();
  }

  return {catLook, catMood, orderCats, catHtml, render, NAMES, COATS};
})();
