// Windows-only fallback for Flutter 3.47.9. From app/ run:
//   node test/run_web_review.cjs
// Requires FLUTTER_ROOT, CHROME_EXECUTABLE, Node and an existing playwright-core.
// Use NODE_PATH if playwright-core lives in another local tools directory.
// No pub get, SDK edits, browser profile changes or copied application files.
const { spawn, execFileSync } = require('node:child_process');
const { existsSync } = require('node:fs');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { chromium } = require('playwright-core');

if (process.platform !== 'win32') throw Error('Use flutter test --platform chrome on other platforms.');
const root = process.env.FLUTTER_ROOT;
if (!root) throw Error('Set FLUTTER_ROOT to the existing SDK.');
const sdk = (...parts) => path.join(root, 'bin', 'cache', ...parts);
const dart = sdk('dart-sdk', 'bin', 'dart.exe');
const packages = path.join(root, 'packages', 'flutter_tools', '.dart_tool', 'package_config.json');
const tool = sdk('flutter_tools.snapshot');
const engine = sdk('flutter_web_sdk', 'canvaskit', 'chromium');
for (const file of [dart, packages, tool, process.env.CHROME_EXECUTABLE,
  path.join(engine, 'canvaskit.js'), path.join(engine, 'canvaskit.wasm')]) {
  if (!file || !existsSync(file)) throw Error('Missing local Flutter or Chrome prerequisite.');
}
const runner = spawn(dart, ['--packages=' + packages, tool, '--no-version-check',
  'test', '--no-pub', '--platform', 'chrome', '--reporter', 'expanded', 'test/web_review.dart'],
  { cwd: path.join(__dirname, '..'), stdio: 'inherit', windowsHide: true });
const exit = new Promise(resolve => runner.once('exit', code => resolve(code ?? 1)));

// Only the test Chrome created by this runner can serve the Web test frame.
function testPorts() {
  const find = [
    '$rootId=' + runner.pid,
    '$parents=@($rootId) + @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$rootId AND Name=\'dartvm.exe\'" | Select-Object -ExpandProperty ProcessId)',
    'foreach($parent in $parents){',
    '  Get-CimInstance Win32_Process -Filter "ParentProcessId=$parent AND Name=\'chrome.exe\'" | ForEach-Object {',
    '    $line=$_.CommandLine',
    '    if($line -match "--remote-debugging-port=(\\d+)"){',
    '      $port=$Matches[1]',
    '      if($line -match "http://localhost:(\\d+)/static/index.html\\?managerUrl="){ "$port,$($Matches[1])" }',
    '    }',
    '  }',
    '}',
  ].join('\n');
  return execFileSync('powershell.exe', ['-NoProfile','-NonInteractive','-Command',find],
    { encoding:'utf8', windowsHide:true, timeout:10000 }).trim().match(/^(\d+),(\d+)$/);
}

async function run() {
  const limit = Date.now() + 150000;
  while (runner.exitCode === null && Date.now() < limit) {
    if (await Promise.race([exit.then(() => true), sleep(2000, false)])) break;
    const ports = testPorts();
    if (!ports) continue;
    const origin = 'http://localhost:' + ports[2];
    // Chrome's process can appear before the debugging port is listening.
    // Retry discovery only. Never rerun a test that has already started.
    let browser;
    try {
      browser = await chromium.connectOverCDP('http://127.0.0.1:' + ports[1], { timeout: 5000 });
    } catch (error) {
      if (error.message.includes('ECONNREFUSED')) continue;
      throw error;
    }
    const page = browser.contexts().flatMap(c => c.pages())
      .find(p => p.url().startsWith(origin + '/static/index.html?managerUrl='));
    if (!page) {
      if (runner.exitCode !== null) return runner.exitCode;
      await browser.close(); // Disconnect this CDP client while the test page opens.
      continue;
    }
    const frame = () => page.frames().find(f => f.url().split('#')[0] === origin + '/web_review.html');
    // Wait for the original test server to answer. Never alter application
    // responses, test selections or assertions. Supply only missing SDK files.
    const response = await page.request.get(origin + '/canvaskit/chromium/canvaskit.js');
    if (response.status() === 404) {
      for (const file of ['canvaskit.js','canvaskit.wasm']) {
        await page.route(origin + '/canvaskit/chromium/' + file, route =>
          route.fulfill({ path:path.join(engine, file),
            contentType:file.endsWith('.js') ? 'application/javascript' : 'application/wasm' }));
      }
      const current = frame();
      if (current) {
        const failed = await current.evaluate(() => performance.getEntriesByType('resource')
          .some(e => e.name.includes('/canvaskit/') && e.responseStatus === 404));
        if (failed) await current.evaluate(() => { setTimeout(() => location.reload(), 0); });
      }
      console.log('Using the local SDK for the two missing CanvasKit assets.');
    }
    return Promise.race([exit, sleep(120000, 1, {ref:false})]);
  }
  return runner.exitCode ?? 1;
}
run().then(code => process.exit(code)).catch(error => {
  console.error(error.message);
  process.exit(runner.exitCode ?? 1);
});
