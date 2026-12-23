// Изскачащи менюта, диалози и известия.

import { h } from '../dom.js';
import { t } from '../i18n.js';

// ---------------------------------------------------------------------------
// Изскачащо меню под бутон
// ---------------------------------------------------------------------------
let openPopover = null;

/**
 * Изскачащо меню, закачено за бутон. content() връща съдържанието при всяко отваряне.
 * Затваря се с Esc, с щракване навън и при отваряне на друго.
 */
export function popover({ button, content, className = '', label }) {
  const panel = h('div', { class: `popover ${className}`.trim(), role: 'dialog', 'aria-label': label, hidden: true });
  button.setAttribute('aria-haspopup', 'dialog');
  button.setAttribute('aria-expanded', 'false');

  const api = {
    el: panel,
    get open() { return !panel.hidden; },
    show() {
      if (openPopover && openPopover !== api) openPopover.hide();
      panel.replaceChildren(...[content()].flat());
      panel.hidden = false;
      button.setAttribute('aria-expanded', 'true');
      openPopover = api;
      const first = panel.querySelector('button, input, select, [tabindex]');
      if (first) first.focus();
    },
    hide(returnFocus = false) {
      if (panel.hidden) return;
      panel.hidden = true;
      button.setAttribute('aria-expanded', 'false');
      if (openPopover === api) openPopover = null;
      if (returnFocus) button.focus();
    },
    toggle() { if (panel.hidden) api.show(); else api.hide(); },
    /** Презарежда съдържанието, ако е отворено. */
    refresh() { if (!panel.hidden) panel.replaceChildren(...[content()].flat()); },
  };
  button.addEventListener('click', () => api.toggle());
  panel.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.stopPropagation(); api.hide(true); }
  });
  return api;
}

document.addEventListener('pointerdown', (e) => {
  if (!openPopover) return;
  const p = openPopover.el;
  if (p.contains(e.target)) return;
  const btn = document.querySelector('[aria-expanded="true"]');
  if (btn && btn.contains(e.target)) return;
  openPopover.hide();
}, true);

export const closePopovers = () => openPopover?.hide();

// ---------------------------------------------------------------------------
// Модални диалози (<dialog>)
// ---------------------------------------------------------------------------
function dialogShell(title, body, actions, onClose) {
  const titleId = `dlg-${Math.random().toString(36).slice(2)}`;
  const dlg = h('dialog', { class: 'dialog', 'aria-labelledby': titleId },
    h('h2', { class: 'dialog__title', id: titleId }, title),
    body,
    actions ? h('div', { class: 'dialog__actions' }, actions) : null);
  dlg.addEventListener('close', () => { onClose?.(); dlg.remove(); });
  document.body.append(dlg);
  return dlg;
}

/** Въвеждане на име; onSubmit(name) връща грешка (текст) или нищо при успех. */
export function promptDialog({ title, label, value = '', submitLabel, onSubmit }) {
  return new Promise((resolve) => {
    const input = h('input', { type: 'text', class: 'dialog__input', value, 'aria-label': label, autocomplete: 'off', spellcheck: 'false' });
    const err = h('p', { class: 'dialog__error', role: 'alert' });
    const ok = h('button', { type: 'submit', class: 'btn btn--primary' }, submitLabel);
    const cancel = h('button', { type: 'button', class: 'btn' }, t('common.cancel'));
    const form = h('form', { class: 'dialog__form' },
      h('label', { class: 'dialog__label' }, label, input), err,
      h('div', { class: 'dialog__actions' }, cancel, ok));
    let result = null;
    const dlg = dialogShell(title, form, null, () => resolve(result));
    cancel.addEventListener('click', () => dlg.close());
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const name = input.value.trim();
      if (!name) { err.textContent = t('preset.nameEmpty'); input.focus(); return; }
      ok.disabled = true;
      const problem = await onSubmit(name);
      ok.disabled = false;
      if (problem) { err.textContent = problem; input.focus(); return; }
      result = name;
      dlg.close();
    });
    dlg.showModal();
    input.focus();
    input.select();
  });
}

/** Потвърждение; връща true при „да“. */
export function confirmDialog({ title, text, confirmLabel, danger = false }) {
  return new Promise((resolve) => {
    let result = false;
    const yes = h('button', { type: 'button', class: `btn ${danger ? 'btn--danger' : 'btn--primary'}` }, confirmLabel);
    const no = h('button', { type: 'button', class: 'btn' }, t('common.cancel'));
    const dlg = dialogShell(title, h('p', { class: 'dialog__text' }, text), [no, yes], () => resolve(result));
    yes.addEventListener('click', () => { result = true; dlg.close(); });
    no.addEventListener('click', () => dlg.close());
    dlg.showModal();
    no.focus();
  });
}

/** Информационен прозорец (За програмата). */
export function infoDialog({ title, body }) {
  const close = h('button', { type: 'button', class: 'btn btn--primary' }, t('common.close'));
  const dlg = dialogShell(title, body, [close]);
  close.addEventListener('click', () => dlg.close());
  dlg.showModal();
  close.focus();
  return dlg;
}

// ---------------------------------------------------------------------------
// Известия
// ---------------------------------------------------------------------------
let toastBox = null;
const TOAST_MS = 4500;

export function toast(text, kind = 'info') {
  if (!toastBox) {
    toastBox = h('div', { class: 'toasts', role: 'status', 'aria-live': 'polite' });
    document.body.append(toastBox);
  }
  const el = h('div', { class: `toast toast--${kind}` }, text);
  toastBox.append(el);
  while (toastBox.children.length > 4) toastBox.firstChild.remove();
  setTimeout(() => el.remove(), kind === 'error' ? TOAST_MS * 1.6 : TOAST_MS);
}
