// Командите на ag03ctl (show, preset, …) през самия AppImage. Изпълнимият файл на Electron
// се преименува на <име>.bin, а на мястото му застава кратък shell скрипт (build/cli-wrapper.sh):
// той пуска Python направо за командите и Electron за всичко останало.
const fs = require('fs');
const path = require('path');

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== 'linux') return;
  const name = context.packager.executableName;
  const exe = path.join(context.appOutDir, name);
  fs.renameSync(exe, `${exe}.bin`);
  const tpl = fs.readFileSync(path.join(__dirname, 'cli-wrapper.sh'), 'utf8');
  fs.writeFileSync(exe, tpl.replaceAll('@BIN@', `${name}.bin`), { mode: 0o755 });
};
