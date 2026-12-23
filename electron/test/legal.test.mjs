// „За програмата“: интерфейсът праща само фиксирани идентификатори (src/main/legal.js), а
// главният процес отказва всичко друго – адреси, пътища, ключове от прототипа.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { LEGAL_MAX_BYTES, LEGAL_TEXTS, LINKS, legalFiles, legalTextPath, linkUrl } from '../src/main/legal.js';

const APP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');   // electron/

// Неща, които не бива да минат за идентификатор
const BAD = [
  undefined, null, '', 0, 42, true, {}, [], ['project'], { id: 'project' },
  '__proto__', 'constructor', 'toString', 'hasOwnProperty', 'valueOf',
  'PROJECT', ' project', 'project ', 'project\n',
  'https://github.com/a-katsarov/ag03-controller', 'file:///etc/passwd', 'javascript:alert(1)',
  '../LICENSE', '/etc/passwd', 'LICENSE', 'chromium', 'x'.repeat(1000),
];

test('app.open-link: трите адреса са точно тези', () => {
  assert.equal(linkUrl('project'), 'https://github.com/a-katsarov/ag03-controller');
  assert.equal(linkUrl('issues'), 'https://github.com/a-katsarov/ag03-controller/issues');
  assert.equal(linkUrl('gpl'), 'https://www.gnu.org/licenses/gpl-3.0.html');
  assert.deepEqual([...LINKS.keys()], ['project', 'issues', 'gpl']);
  for (const url of LINKS.values()) assert.match(url, /^https:\/\//);
});

test('app.open-link: непознат идентификатор се отказва', () => {
  for (const id of BAD) assert.equal(linkUrl(id), null, `linkUrl(${JSON.stringify(id)})`);
  assert.equal(linkUrl('license'), null);
});

const PACKAGED = {
  packaged: true,
  resourcesPath: '/tmp/.mount_AG03xx/resources',
  execPath: '/tmp/.mount_AG03xx/ag03ctl.bin',
  appRoot: '/tmp/.mount_AG03xx/resources/app.asar',
};

test('app.read-legal: само license, notice и electron', () => {
  const files = legalFiles(PACKAGED);
  assert.deepEqual(LEGAL_TEXTS, ['license', 'notice', 'electron']);
  assert.equal(legalTextPath('license', files), files.license);
  assert.equal(legalTextPath('notice', files), files.notice);
  assert.equal(legalTextPath('electron', files), files.electron);
  for (const id of BAD) assert.equal(legalTextPath(id, files), null, `legalTextPath(${JSON.stringify(id)})`);
  assert.equal(legalTextPath('project', files), null);
});

test('AppImage: лицензите на проекта са в resources, тези на Electron и Chromium – до изпълнимия файл', () => {
  assert.deepEqual(legalFiles(PACKAGED), {
    license: '/tmp/.mount_AG03xx/resources/LICENSE.ag03ctl',
    notice: '/tmp/.mount_AG03xx/resources/NOTICE.ag03ctl.md',
    electron: '/tmp/.mount_AG03xx/LICENSE.electron.txt',
    chromium: '/tmp/.mount_AG03xx/LICENSES.chromium.html',
  });
  // Имената съвпадат с extraResources в electron-builder.yml
  const yml = fs.readFileSync(path.join(APP_ROOT, 'electron-builder.yml'), 'utf8');
  assert.match(yml, /from: \.\.\/LICENSE\n\s+to: LICENSE\.ag03ctl\n/);
  assert.match(yml, /from: \.\.\/NOTICE\.md\n\s+to: NOTICE\.ag03ctl\.md\n/);
});

test('разработка: ../LICENSE и ../NOTICE.md спрямо electron/ и node_modules/electron/dist', (t) => {
  const files = legalFiles({ packaged: false, resourcesPath: '/nowhere', execPath: '/nowhere/electron', appRoot: APP_ROOT });
  const root = path.resolve(APP_ROOT, '..');
  const dist = path.join(APP_ROOT, 'node_modules', 'electron', 'dist');
  assert.deepEqual(files, {
    license: path.join(root, 'LICENSE'),
    notice: path.join(root, 'NOTICE.md'),
    electron: path.join(dist, 'LICENSE'),
    chromium: path.join(dist, 'LICENSES.chromium.html'),
  });
  // Истинските файлове: GPLv3 и NOTICE.md са под границата за четене
  const gpl = fs.readFileSync(files.license, 'utf8');
  assert.match(gpl, /GNU GENERAL PUBLIC LICENSE\s+Version 3, 29 June 2007/);
  assert.ok(gpl.length < LEGAL_MAX_BYTES);
  assert.match(fs.readFileSync(files.notice, 'utf8'), /linux-agctl/);
  if (!fs.existsSync(dist)) {
    t.diagnostic('няма node_modules/electron: файловете на Electron не са проверени');
    return;
  }
  assert.ok(fs.statSync(files.electron).size < LEGAL_MAX_BYTES);
  assert.ok(fs.existsSync(files.chromium));
});

test('about.js: всички текстове на диалога ги има на двата езика', () => {
  const src = fs.readFileSync(path.join(APP_ROOT, 'src', 'renderer', 'ui', 'about.js'), 'utf8');
  const keys = [...new Set([...src.matchAll(/\bt\('([\w.]+)'/g)].map((m) => m[1]))];
  assert.ok(keys.length > 15, `намерени ключове: ${keys.length}`);
  for (const code of ['en', 'bg']) {
    const dict = JSON.parse(fs.readFileSync(path.join(APP_ROOT, 'src', 'renderer', 'i18n', `${code}.json`), 'utf8'));
    for (const k of [...keys, 'err.app_legal_missing', 'err.app_open_failed']) {
      assert.ok(typeof dict[k] === 'string' && dict[k].length > 0, `${code}.json: ${k}`);
    }
    assert.ok(!/либ[аи]/i.test(JSON.stringify(dict)), `${code}.json: „либа“`);
  }
});
