// „За програмата“: адресите и файловете с лицензите. Интерфейсът никога не праща адрес или
// път, а само един от фиксираните идентификатори по-долу; всичко друго се отказва.
//
// Без import от electron, за да се тества под Node (test/legal.test.mjs).

import path from 'node:path';

/** Адресите, които интерфейсът може да отвори в браузъра (app.open-link {id}). */
export const LINKS = new Map([
  ['project', 'https://github.com/a-katsarov/ag03-controller'],
  ['issues', 'https://github.com/a-katsarov/ag03-controller/issues'],
  ['gpl', 'https://www.gnu.org/licenses/gpl-3.0.html'],
]);

/** Текстовете, които интерфейсът може да прочете (app.read-legal {id}). */
export const LEGAL_TEXTS = ['license', 'notice', 'electron'];

/** Над това файлът не се чете (истинските са под 40 KB; LICENSES.chromium.html не се чете). */
export const LEGAL_MAX_BYTES = 512 * 1024;

const isId = (v) => typeof v === 'string' && v.length > 0 && v.length <= 32;

/** Адресът за app.open-link или null при непознат идентификатор. */
export function linkUrl(id) {
  return isId(id) && LINKS.has(id) ? LINKS.get(id) : null;
}

/**
 * Къде са файловете.
 * Пакетирано (AppImage): LICENSE.ag03ctl и NOTICE.ag03ctl.md са в resources (extraResources в
 * electron-builder.yml), а LICENSE.electron.txt и LICENSES.chromium.html – до изпълнимия файл.
 * При разработка: ../LICENSE и ../NOTICE.md спрямо electron/ и node_modules/electron/dist.
 */
export function legalFiles({ packaged, resourcesPath, execPath, appRoot }) {
  if (packaged) {
    const exeDir = path.dirname(execPath);
    return {
      license: path.join(resourcesPath, 'LICENSE.ag03ctl'),
      notice: path.join(resourcesPath, 'NOTICE.ag03ctl.md'),
      electron: path.join(exeDir, 'LICENSE.electron.txt'),
      chromium: path.join(exeDir, 'LICENSES.chromium.html'),
    };
  }
  const dist = path.join(appRoot, 'node_modules', 'electron', 'dist');
  return {
    license: path.resolve(appRoot, '..', 'LICENSE'),
    notice: path.resolve(appRoot, '..', 'NOTICE.md'),
    electron: path.join(dist, 'LICENSE'),
    chromium: path.join(dist, 'LICENSES.chromium.html'),
  };
}

/** Пътят на текста за app.read-legal или null при непознат идентификатор. */
export function legalTextPath(id, files) {
  return isId(id) && LEGAL_TEXTS.includes(id) ? files[id] : null;
}
