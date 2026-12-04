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

  return {catLook, NAMES, COATS};
})();
