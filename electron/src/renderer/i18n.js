// Преводите: t('ключ', {параметри}). Текстовете са в i18n/en.json и i18n/bg.json.
// Английският е основен: липсващ ключ в друг език се взима от него, а липсващ и там
// се показва като самия ключ (лесно се забелязва).

let lang = 'en';
let dict = {};
let fallback = {};
const listeners = new Set();

export const LANGS = ['en', 'bg'];

/** Задава езика синхронно (ползва се и от тестовете). */
export function setLocale(code, strings, fallbackStrings = strings) {
  lang = LANGS.includes(code) ? code : 'en';
  dict = strings || {};
  fallback = fallbackStrings || {};
  if (typeof document !== 'undefined') document.documentElement.lang = lang;
  for (const fn of listeners) fn(lang);
}

async function fetchDict(code) {
  const r = await fetch(`./i18n/${code}.json`);
  if (!r.ok) throw new Error(`i18n/${code}.json: ${r.status}`);
  return r.json();
}

/** Зарежда езика от i18n/<код>.json (английският винаги е резерва). */
export async function loadLocale(code) {
  const en = await fetchDict('en');
  const strings = code === 'en' ? en : await fetchDict(code).catch(() => en);
  setLocale(code, strings, en);
}

export const getLang = () => lang;
export const onLocale = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };

/** Текст по ключ; {име} се заменя с params.име. */
export function t(key, params) {
  let str = dict[key] ?? fallback[key] ?? key;
  if (params) str = str.replace(/\{(\w+)\}/g, (m, k) => (params[k] === undefined ? m : String(params[k])));
  return str;
}

/** Десетичният знак на текущия език. */
export const decimalSep = () => (lang === 'bg' ? ',' : '.');
