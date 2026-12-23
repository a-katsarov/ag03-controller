// Екраните извън главния: свързване, „Търся AG03…“ и грешка при пускането.

import { h } from './dom.js';
import { t } from './i18n.js';

export function connectingScreen() {
  return h('section', { class: 'screen screen--connecting', 'aria-live': 'polite' },
    h('p', { class: 'screen__text' }, t('start.connecting')));
}

/** Миксерът не е намерен; Python частта опитва отново сама. */
export function waitingScreen({ message, onDemo }) {
  const demo = h('button', { type: 'button', class: 'btn btn--primary screen__action' }, t('wait.demo'));
  demo.addEventListener('click', onDemo);
  return h('section', { class: 'screen screen--waiting', 'aria-live': 'polite' },
    h('h1', { class: 'screen__title' }, t('wait.title')),
    h('p', { class: 'screen__text' }, t('wait.connect')),
    message ? h('p', { class: 'screen__detail' }, message) : null,
    h('p', { class: 'screen__note' }, t('wait.retry')),
    demo,
    h('p', { class: 'screen__note' }, t('wait.demoNote')));
}

const REASONS = {
  'no-python': 'error.noPython',
  spawn: 'error.spawn',
  'no-package': 'error.noPackage',
  'old-package': 'error.oldPackage',
  import: 'error.import',
  'no-hello': 'error.noHello',
  crash: 'error.crash',
};

/** Python частта не тръгна или спря. */
export function errorScreen({ status, onRetry }) {
  const retry = h('button', { type: 'button', class: 'btn btn--primary screen__action' }, t('error.retry'));
  retry.addEventListener('click', onRetry);
  const reason = REASONS[status.reason] || 'error.crash';
  const detail = [status.message, status.stderr].filter(Boolean).join('\n').trim();
  return h('section', { class: 'screen screen--error', role: 'alert' },
    h('h1', { class: 'screen__title' }, t('error.title')),
    h('p', { class: 'screen__text' }, t(reason, { command: status.command || 'python3' })),
    detail ? h('details', { class: 'screen__details' },
      h('summary', {}, t('error.details')),
      h('pre', { class: 'screen__pre' }, detail)) : null,
    retry);
}
