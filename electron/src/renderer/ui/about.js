// „За програмата“ по образа на AdwAboutDialog (GNOME): икона, име, версия, описание,
// авторски права и кратката правна бележка, която иска GPLv3 (§0 „Appropriate Legal Notices“,
// §5(d)): че няма гаранция, че програмата може да се разпространява и променя по GPL и къде е
// пълният текст. Отдолу са редовете към проекта, към докладване на проблем, към лиценза и към
// кода от други проекти; последните два са подизгледи в същия диалог с бутон „Назад“.
//
// Текстовете се четат от файловете, които идват с програмата, без мрежа. Интерфейсът праща
// само фиксирани идентификатори; адресите и пътищата знае главният процес (src/main/legal.js).
//
// Клавиатура: при отваряне фокусът е на „Затвори“, в подизглед – на „Назад“, а при връщане – на
// реда, който го е отворил. Esc затваря диалога (вграденото поведение на <dialog>), „Назад“ и
// Alt+← връщат към главния изглед.

import { h, icon, nextId } from '../dom.js';
import { t } from '../i18n.js';
import * as proto from '../proto.js';
import { toast } from './overlays.js';

// Само за показване; адресът, който се отваря, е в src/main/legal.js (id 'gpl').
const GPL_SHOWN = 'www.gnu.org/licenses/gpl-3.0.html';

/**
 * NOTICE.md е с твърди нови редове на ~115 знака, а полето събира ~85: редовете на всеки абзац
 * (и на всяка точка от списък) се сглобяват в един, за да се пренасят по ширината на полето.
 * Заглавията, празните редове и блоковете с код (текстът на MIT) остават както са.
 */
function reflowMarkdown(text) {
  const out = [];
  let code = false;
  let prose = false;   // последният ред е текст, към който може да се добави следващият
  for (const line of text.split('\n')) {
    if (line.startsWith('```')) {
      code = !code;
      out.push(line);
      prose = false;
    } else if (code || !line.trim() || line.startsWith('#') || /^\s*([-*]|\d+\.) /.test(line)) {
      out.push(line);
      prose = !code && !!line.trim() && !line.startsWith('#');
    } else if (prose) {
      out[out.length - 1] += ` ${line.trim()}`;
    } else {
      out.push(line);
      prose = true;
    }
  }
  return out.join('\n');
}

/**
 * Отваря диалога. Връща {el, open(view), back(), close()}; open('license' | 'notices')
 * връща обещание, което се изпълнява, когато текстовете са заредени (ползва се от снимките).
 */
export function aboutDialog({ version, model, firmware }) {
  const fail = (e) => toast(e.message || String(e), 'error');

  // Всеки текст се чете най-много веднъж за отворения диалог.
  const texts = new Map();
  const readText = (id) => {
    if (!texts.has(id)) texts.set(id, proto.readLegal(id).catch((e) => ({ ok: false, error: e.message })));
    return texts.get(id);
  };

  const row = (label, iconName, onClick, title) => {
    const b = h('button', { type: 'button', class: 'about__row', title },
      h('span', { class: 'about__row-label' }, label), icon(iconName, 16));
    b.addEventListener('click', onClick);
    return b;
  };
  const linkRow = (id, label) => row(label, 'external', () => proto.openLink(id).catch(fail), t('about.external'));

  // ---- главният изглед ------------------------------------------------------------------
  const nameId = nextId('about');
  const rowLicense = row(t('about.license'), 'chevronRight', () => open('license'));
  const rowNotices = row(t('about.notices'), 'chevronRight', () => open('notices'));
  const main = h('div', { class: 'about__view about__main' },
    h('img', { class: 'about__icon', src: 'app-icon.png', alt: '', width: 96, height: 96 }),
    h('h2', { class: 'about__name', id: nameId }, t('about.title')),
    h('p', { class: 'about__version' }, t('about.version', { version })),
    h('p', { class: 'about__desc' }, t('about.text')),
    model ? h('p', { class: 'about__device' }, t('about.device', { model, firmware: firmware || '' })) : null,
    h('p', { class: 'about__copy' }, t('about.copyright')),
    h('p', { class: 'about__legal' }, t('about.legal')),
    h('p', { class: 'about__legal' }, t('about.yamaha')),
    h('div', { class: 'about__rows' },
      linkRow('project', t('about.project')),
      linkRow('issues', t('about.issues')),
      rowLicense,
      rowNotices));

  // ---- подизгледите -----------------------------------------------------------------------
  /** Поле за текста на файл; scroll – самото поле се превърта (лицензът), label – за четеца. */
  const textBox = ({ scroll = false, label = null } = {}) => h('pre', {
    class: `about__text${scroll ? ' about__scroll' : ''}`, tabindex: scroll ? '0' : null, 'aria-label': label, 'aria-busy': 'true',
  }, t('about.loading'));

  /** Слага текста на файла в полето, а ако файлът липсва – ясна бележка на негово място. */
  const fillText = (id, pre) => readText(id).then((r) => {
    pre.removeAttribute('aria-busy');
    if (r.ok) {
      pre.textContent = id === 'notice' ? reflowMarkdown(r.text) : r.text;
      return;
    }
    const scroll = pre.classList.contains('about__scroll');
    pre.replaceWith(h('div', { class: `about__missing${scroll ? ' about__scroll' : ''}`, role: 'alert' },
      h('p', {}, t('about.missing')),
      r.file ? h('p', { class: 'about__path' }, r.file) : null));
  });

  function subView(title, content, ready) {
    const back = h('button', { type: 'button', class: 'btn about__back' }, icon('back', 16), t('about.back'));
    back.addEventListener('click', () => goBack());
    const el = h('div', { class: 'about__view about__sub' },
      h('div', { class: 'about__bar' }, back, h('h2', { class: 'about__subtitle' }, title)),
      content);
    return { el, back, ready };
  }

  function licenseView() {
    const pre = textBox({ scroll: true, label: t('about.licenseText') });
    const online = h('button', { type: 'button', class: 'about__link', title: t('about.external') }, GPL_SHOWN, icon('external', 12));
    online.addEventListener('click', () => proto.openLink('gpl').catch(fail));
    return subView(t('about.license'), [
      h('p', { class: 'about__note' }, t('about.licenseNote')),
      pre,
      h('p', { class: 'about__online' }, t('about.gplOnline'), ' ', online),
    ], fillText('license', pre));
  }

  function noticesView() {
    const notice = textBox();
    const electron = textBox();
    const chromium = h('button', { type: 'button', class: 'btn about__chromium-open', title: t('about.external') },
      t('about.chromiumOpen'), icon('external', 14));
    chromium.addEventListener('click', () => proto.openChromiumLicenses().catch(fail));
    return subView(t('about.notices'), [
      h('p', { class: 'about__note' }, t('about.noticesIntro')),
      h('div', { class: 'about__scroll about__docs', tabindex: '0', 'aria-label': t('about.notices') },
        h('h3', { class: 'about__head' }, t('about.noticeHead')), notice,
        h('h3', { class: 'about__head' }, t('about.electronHead')), electron),
      h('div', { class: 'about__chromium' }, h('p', {}, t('about.chromium')), chromium),
    ], Promise.all([fillText('notice', notice), fillText('electron', electron)]));
  }

  let sub = null;
  let returnTo = null;

  function open(view) {
    sub?.el.remove();
    sub = view === 'license' ? licenseView() : noticesView();
    returnTo = view === 'license' ? rowLicense : rowNotices;
    main.hidden = true;
    dlg.insertBefore(sub.el, actions);
    sub.back.focus();
    return sub.ready;
  }

  function goBack() {
    if (!sub) return;
    sub.el.remove();
    sub = null;
    main.hidden = false;
    returnTo?.focus();
  }

  // ---- диалогът ------------------------------------------------------------------------------
  const close = h('button', { type: 'button', class: 'btn btn--primary' }, t('common.close'));
  const actions = h('div', { class: 'dialog__actions' }, close);
  const dlg = h('dialog', { class: 'dialog about-dlg', 'aria-labelledby': nameId }, main, actions);
  close.addEventListener('click', () => dlg.close());
  dlg.addEventListener('keydown', (e) => {
    if (sub && ((e.altKey && e.key === 'ArrowLeft') || e.key === 'BrowserBack')) {
      e.preventDefault();
      goBack();
    }
  });
  dlg.addEventListener('close', () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
  close.focus();
  return { el: dlg, open, back: goBack, close: () => dlg.close() };
}
