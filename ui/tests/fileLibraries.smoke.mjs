// Build first with npm run build. Set LIBRARY_SCREENSHOT_DIR to save previews.
import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');

const assetNames = {
  nam: ['Blackface Chime', 'Tweed Deluxe', 'Silver Jubilee', 'Brit Plexi Lead', 'Class A Top Boost', 'Blue Note Drive', 'Midnight Bassman', 'Studio Clean', 'Velvet Fuzz', 'AC30 Brilliant', 'Brown Panel Crunch', 'Germanium Boost', 'Low Watt Breakup', 'Orange Stack', 'Edge of Clean', 'British Half Stack', 'Silicon Fuzz', 'Deluxe Tremolo'],
  ir: ['Alnico Blue 2×12', 'Greenback 4×12', 'Creamback 1×12', 'Blackface Open Back', 'Vintage 30 4×12', 'Jensen Ceramic 2×10', 'Silver Bell 2×12', 'Studio Ribbon Blend', 'Modern Oversized 4×12', 'Tweed Alnico 1×12', 'Bass Cab 8×10', 'Ceramic Punch 2×12', 'British Blue Room', 'Dual Ribbon Mix', 'Creamback Far Field', 'Panel Close Mic', 'Open Back Room', 'EV 1×12'],
};
const archiveNames = ['Studio Baseline', 'Autumn Live Set', 'Before Pedal Update', 'Rehearsal Rig', 'Acoustic Session', 'Weekend Setlist', 'Studio B Handoff', 'Sunday Session', 'Clean Amp Collection', 'Spring Tour Rig', 'Songwriting Setup', 'October Session', 'First Recordings', 'Practice Setup', 'Home Rig', 'Live Backup', 'Studio Archive', 'Demo Sessions'];
const recordingNames = ['Late Night Groove', 'Pocket Drums 96', 'Warmup Jam', 'Tape Keys', 'Glass Harmonics', 'Shuffle Backing', 'Neon Riff', 'Brush Kit Fill', 'Verse Sketch', 'Soft Arpeggio', 'Bridge Idea', 'Ambient Swell', 'Half-Time Drums', 'Clean Verse', 'Outro Layers', 'Fretboard Sketch', 'Analog Hats', 'Rhythm Draft'];
const dateAt = index => new Date(Date.UTC(2026, 10, 18 - index, 14, 30)).toISOString();
const timestamps = index => ({
  addedAt: index === 3 ? undefined : dateAt(index),
  modifiedAt: index === 3 ? dateAt(index) : dateAt(40 - index),
});
const archives = archiveNames.map((name, index) => ({ name: `artemis-houston-${name}.zip`, size: 1048576 * (18 + index * 3), ...timestamps(index) }));
const recordings = recordingNames.map((name, index) => ({
  name: index % 2 === 0 ? name : `${name}.wav`, path: name, ...timestamps(index),
  kind: index % 2 === 0 ? 'recording' : 'file', category: index % 2 === 0 ? 'recordings' : 'imports', manageable: index !== 13,
}));
const assets = kind => assetNames[kind].map((name, index) => ({
  name: `${name}.${kind === 'nam' ? 'nam' : 'wav'}`, path: name, kind: 'file',
  category: index % 5 === 3 ? 'imports' : 'data', ...timestamps(index),
  presetUsages: index === 0 ? [{ name: 'Studio' }] : [],
  group: kind === 'ir' ? 'Cabinet IR' : index % 4 === 1 ? 'Pedal capture' : 'Amp capture',
}));

const server = createServer(async (request, response) => {
  try {
    const pathname = new URL(request.url, 'http://localhost').pathname;
    const filename = new URL('../dist' + (pathname === '/' ? '/index.html' : pathname), import.meta.url);
    const content = await readFile(filename);
    response.setHeader('Content-Type', pathname.endsWith('.js') ? 'text/javascript' : pathname.endsWith('.css') ? 'text/css'
      : pathname === '/' ? 'text/html' : 'application/octet-stream');
    response.end(content);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));

let browser;
try {
  const output = process.env.LIBRARY_SCREENSHOT_DIR;
  if (output) await mkdir(output, { recursive: true });
  browser = await chromium.launch({ ...(process.env.CHROMIUM_BIN ? { executablePath: process.env.CHROMIUM_BIN } : {}), args: ['--no-sandbox'] });
  const page = await browser.newPage({ viewport: { width: 1560, height: 720 }, hasTouch: true, locale: 'en-GB', timezoneId: 'Europe/London' });
  const usb = { mode: 'local', installed: true, available: true, localMounted: true };
  let populated = false;
  const renames = [];
  await page.route('**/api/**', async route => {
    const { pathname, searchParams } = new URL(route.request().url());
    if (pathname === '/api/storage/archive/rename' || pathname === '/api/files/rename') {
      renames.push({ pathname, data: route.request().postDataJSON() });
    }
    const volume = { total: 100, used: 30, available: 70, categories: [] };
    const results = {
      '/api/catalog': { version: 'test', instanceId: 'test', apps: [{ appId: 'houston', title: 'Houston', installed: true }], websites: [] },
      '/api/usb-transfer': { usb },
      '/api/files/storage': { usb, trashSize: 0, userVolume: volume, dataPartition: volume },
      '/api/storage/archives': { usb, archives: populated ? archives : [] },
      '/api/files/audio-library': { usb, entries: populated ? recordings : [] },
      '/api/files': { entries: [] },
      '/api/updates/status': { update: { state: 'idle' } },
    };
    const result = pathname === '/api/files/asset-library'
      ? { usb, entries: populated ? assets(searchParams.get('kind')) : [] }
      : results[pathname];
    await route.fulfill({ json: { ok: true, ...result } });
  });
  await page.goto(`http://127.0.0.1:${server.address().port}`);
  const groups = page.getByRole('navigation', { name: 'Launchpad sections' });
  const scrollGrid = page.locator('.library-grid');
  const cards = scrollGrid.locator('.library-entry');
  const safeArea = () => page.locator('html').evaluate(html => getComputedStyle(html).getPropertyValue('--osk-safe-area').trim());
  const keyboard = page.locator('.osk-root--visible');
  const waitForSearchKeyboard = async () => {
    await keyboard.waitFor();
    await page.waitForFunction(() => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--osk-visible-height')) > 0);
    await keyboard.evaluate(node => Promise.allSettled(node.getAnimations().map(animation => animation.finished)));
    assert.equal(await safeArea(), '0px');
  };


  for (const [label, slug] of [['Archive', 'archive'], ['NAM', 'nam'], ['IR', 'ir'], ['Recordings', 'recordings']]) {
    populated = false;
    await groups.getByRole('button', { name: 'Files', exact: true }).tap();
    const files = page.getByRole('navigation', { name: 'Files pages' });
    if (label === 'Archive') {
      await files.getByRole('button', { name: 'Storage', exact: true }).tap();
      await page.getByRole('button', { name: 'Archives', exact: true }).tap();
    } else {
      const tileLabel = slug === 'recordings' ? 'Tracks' : label;
      const tile = files.getByRole('group', { name: tileLabel, exact: true });
      const wizard = page.getByRole('main', { name: `${label} USB transfer` });
      const back = groups.getByRole('button', { name: 'Back', exact: true });
      const bounds = await tile.boundingBox();
      await page.touchscreen.tap(bounds.x + 8, bounds.y + 8);
      await wizard.waitFor();
      await back.tap();
      await tile.getByRole('button', { name: `Import ${tileLabel}` }).tap();
      await wizard.waitFor();
      await back.tap();
      await tile.getByRole('button', { name: `${tileLabel} Library` }).tap();
    }

    const title = `${label} Library`;
    const library = page.getByRole('main', { name: title });
    const toolbar = library.getByRole('navigation', { name: `${title} actions` });
    const search = library.getByRole('searchbox');
    const rename = toolbar.getByRole('button', { name: 'Rename' });
    const emptyHeading = library.getByRole('heading', { name: `Your ${title} Is Empty.` });
    await emptyHeading.waitFor();
    const emptyState = emptyHeading.locator('..');
    assert.equal(await emptyState.getByRole('button').count(), 0);
    assert.equal(await emptyState.locator('p').evaluate(node => getComputedStyle(node).color), 'rgb(241, 80, 37)');
    const centering = await emptyState.evaluate(state => {
      const grid = state.parentElement.getBoundingClientRect();
      const children = [...state.children].map(child => child.getBoundingClientRect());
      return (children[0].top + children.at(-1).bottom - grid.top - grid.bottom) / 2;
    });
    assert.ok(Math.abs(centering) < 1, `${title} empty state is vertically off-centre`);
    const navbarTitle = page.locator('.top-nav-title');
    assert.equal(await navbarTitle.textContent(), title);
    assert.ok(await navbarTitle.evaluate(element => element.scrollWidth <= element.clientWidth));
    assert.equal(await rename.isDisabled(), true);
    const emptyHeadingBox = await emptyHeading.boundingBox();

    await search.tap();
    await waitForSearchKeyboard();
    assert.deepEqual(await emptyHeading.boundingBox(), emptyHeadingBox);
    await page.mouse.move(1, 1);
    await page.evaluate(() => document.fonts.ready);
    if (output) await page.screenshot({ path: join(output, `${slug}-empty-search.png`) });
    await keyboard.getByRole('button', { name: 'HIDE', exact: true }).tap();
    await keyboard.waitFor({ state: 'hidden' });
    assert.deepEqual(await emptyHeading.boundingBox(), emptyHeadingBox);

    populated = true;
    await toolbar.getByRole('button', { name: 'Refresh' }).tap();
    await cards.nth(17).waitFor();
    assert.equal(await cards.count(), 18);
    assert.ok(Math.abs((await cards.first().boundingBox()).height - 112) < 2);
    const navbarBox = await page.locator('.top-nav').boundingBox();
    const searchBox = await library.locator('.library-search-row').boundingBox();
    const gridBox = await scrollGrid.boundingBox();
    assert.equal(searchBox.height, navbarBox.height);
    assert.equal(searchBox.y, navbarBox.y + navbarBox.height);
    assert.equal(gridBox.width, searchBox.width);
    assert.equal(gridBox.y, searchBox.y + searchBox.height);
    assert.equal(await scrollGrid.evaluate(grid => getComputedStyle(grid).gridTemplateColumns.split(' ').length), 3);
    const actionWidths = await toolbar.getByRole('button').evaluateAll(buttons => buttons.map(button => button.getBoundingClientRect().width));
    assert.ok(Math.max(...actionWidths) - Math.min(...actionWidths) < 1);
    assert.ok(await toolbar.getByRole('button').evaluateAll(buttons => buttons.every(button => {
      const label = button.querySelector('span');
      const icon = button.querySelector('svg');
      return icon.getBoundingClientRect().right <= label.getBoundingClientRect().left && label.scrollWidth <= label.clientWidth;
    })));
    assert.ok(await scrollGrid.evaluate(grid => grid.scrollHeight > grid.clientHeight));
    const toolbarBox = await toolbar.boundingBox();
    await scrollGrid.evaluate(grid => { grid.scrollTop = grid.scrollHeight; });
    assert.deepEqual(await toolbar.boundingBox(), toolbarBox);
    await scrollGrid.evaluate(grid => { grid.scrollTop = 0; });

    const nameSort = library.getByRole('button', { name: 'Sort By Name' });
    const dateSort = library.getByRole('button', { name: 'Sort By Date Added' });
    const cardNames = () => cards.locator('strong').allTextContents();
    const setSort = async (button, order) => {
      if (await button.getAttribute('aria-description') !== order) await button.tap();
      if (await button.getAttribute('aria-description') !== order) await button.tap();
      assert.equal(await button.getAttribute('aria-description'), order);
      assert.equal((await button.boundingBox()).height, searchBox.height);
      const activeStyle = await button.evaluate(node => ({
        background: getComputedStyle(node).backgroundColor,
        strokeWidth: getComputedStyle(node.querySelector('svg')).strokeWidth,
      }));
      assert.deepEqual(activeStyle, { background: 'rgb(241, 80, 37)', strokeWidth: '3px' });
    };
    const fixtures = label === 'Archive' ? archiveNames : label === 'Recordings' ? recordingNames : assetNames[slug];
    const alphabetised = [...fixtures].sort(new Intl.Collator('en-GB', { numeric: true, sensitivity: 'base' }).compare);
    await setSort(nameSort, 'ascending');
    assert.deepEqual(await cardNames(), alphabetised);
    await scrollGrid.evaluate(grid => { grid.scrollTop = grid.scrollHeight; });
    await setSort(nameSort, 'descending');
    assert.equal(await scrollGrid.evaluate(grid => grid.scrollTop), 0);
    assert.deepEqual(await cardNames(), [...alphabetised].reverse());
    await setSort(dateSort, 'ascending');
    assert.deepEqual(await cardNames(), [...fixtures].reverse());
    await setSort(dateSort, 'descending');
    assert.deepEqual(await cardNames(), fixtures);

    const showNameSort = slug === 'nam' || slug === 'ir';
    if (showNameSort) await setSort(nameSort, 'ascending');
    const firstCardBox = await cards.first().boundingBox();
    await search.tap();
    await waitForSearchKeyboard();
    assert.deepEqual(await scrollGrid.boundingBox(), gridBox);
    assert.deepEqual(await cards.first().boundingBox(), firstCardBox);
    assert.equal(await scrollGrid.evaluate(grid => grid.scrollTop), 0);
    if (output) await page.screenshot({ path: join(output, `${slug}-populated-search.png`) });
    if (slug === 'archive') {
      const del = keyboard.getByRole('button', { name: 'DEL', exact: true });
      const box = await del.boundingBox();
      const touch = await page.context().newCDPSession(page);
      const point = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
      const searchText = 'Test held delete';
      await search.fill(searchText);
      await del.tap();
      assert.equal(await search.inputValue(), searchText.slice(0, -1));

      await search.fill(searchText);
      await search.evaluate(input => {
        input.dataset.backspaces = '0';
        input.addEventListener('keydown', event => {
          if (event.key === 'Backspace') input.dataset.backspaces = String(Number(input.dataset.backspaces) + 1);
        });
      });
      await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [point] });
      await page.waitForFunction(() => document.querySelector('.osk-key--delete-held')?.getAnimations()[0]?.currentTime >= 350);
      assert.equal(await search.inputValue(), searchText);
      const midway = await del.evaluate(key => getComputedStyle(key).backgroundColor);
      assert.notEqual(midway, 'rgb(18, 18, 18)');
      assert.notEqual(midway, 'rgb(230, 57, 70)');
      await page.waitForFunction(() => document.querySelector('.library-search input')?.value === '');
      await del.evaluate(key => Promise.allSettled(key.getAnimations().map(animation => animation.finished)));
      assert.equal(await del.evaluate(key => getComputedStyle(key).backgroundColor), 'rgb(230, 57, 70)');
      await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      assert.equal(await search.getAttribute('data-backspaces'), '1');
      assert.equal(await del.evaluate(key => getComputedStyle(key).backgroundColor), 'rgb(18, 18, 18)');

      await search.fill(searchText);
      await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [point] });
      await touch.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] });
      await page.waitForTimeout(1050);
      assert.equal(await search.inputValue(), searchText);
      await touch.detach();
    }
    await search.fill('unlikely filename');
    await library.getByRole('heading', { name: /^No matching/ }).waitFor();
    await search.fill('');
    for (const index of [0, 1, 3, 5, 6, 8]) {
      await cards.nth(index).getByRole('checkbox').tap();
      assert.equal(await safeArea(), '0px');
    }
    await keyboard.waitFor({ state: 'hidden' });
    assert.equal(await library.getByRole('checkbox', { checked: true }).count(), 6);
    assert.equal(await rename.isDisabled(), true);
    const deleteAction = toolbar.getByRole('button', { name: 'Delete (6)', exact: true });
    await deleteAction.waitFor();
    assert.ok(await deleteAction.locator('span').evaluate(label => label.scrollWidth <= label.clientWidth));
    const deleteColours = await deleteAction.evaluate(node => {
      const style = getComputedStyle(node);
      return [style.color, style.backgroundColor];
    });
    assert.deepEqual(deleteColours, ['rgb(255, 255, 255)', 'rgb(230, 57, 70)']);
    await scrollGrid.evaluate(grid => { grid.scrollTop = 0; });
    await page.mouse.move(1, 1);
    await page.evaluate(() => document.fonts.ready);
    if (output) await page.screenshot({ path: join(output, `${slug}-library.png`) });
    const selectedNames = () => library.getByRole('checkbox', { checked: true })
      .evaluateAll(inputs => inputs.map(input => input.getAttribute('aria-label')).sort());
    const selection = await selectedNames();
    if (showNameSort) await setSort(dateSort, 'ascending');
    else await setSort(nameSort, 'ascending');
    assert.deepEqual(await selectedNames(), selection);
    await setSort(dateSort, 'descending');

    await toolbar.getByRole('button', { name: 'Delete (6)', exact: true }).tap();
    const deleteDialog = page.getByRole('dialog', { name: /^Delete 6/ });
    await deleteDialog.waitFor();
    assert.equal(await deleteDialog.getByRole('textbox').count(), 0);
    assert.equal(await safeArea(), '0px');
    await deleteDialog.getByRole('button', { name: 'Cancel' }).tap();

    await toolbar.getByRole('button', { name: 'Select all results' }).tap();
    assert.equal(await library.getByRole('checkbox', { checked: true }).count(), label === 'Recordings' ? 17 : 18);
    await toolbar.getByRole('button', { name: 'Clear results' }).tap();
    await cards.first().getByRole('checkbox').tap();
    await rename.tap();
    const renameDialog = page.getByRole('dialog');
    await renameDialog.getByRole('textbox').waitFor();
    await keyboard.waitFor();
    await keyboard.getByRole('button', { name: 'HIDE' }).tap();
    await renameDialog.getByRole('button', { name: 'Cancel' }).tap();
    await renameDialog.waitFor({ state: 'hidden' });
    await keyboard.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => getComputedStyle(document.documentElement).getPropertyValue('--osk-safe-area').trim() === '0px');

    await rename.tap();
    await renameDialog.getByRole('textbox').fill('Renamed example');
    await keyboard.getByRole('button', { name: 'HIDE' }).tap();
    const save = renameDialog.getByRole('button', { name: 'Save', exact: true });
    if (slug === 'nam' || slug === 'ir') {
      assert.ok(await save.isDisabled());
      await renameDialog.getByRole('button', { name: /Renaming may break/, pressed: false }).tap();
    }
    await save.tap();
    await renameDialog.waitFor({ state: 'hidden' });
    await keyboard.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => getComputedStyle(document.documentElement).getPropertyValue('--osk-safe-area').trim() === '0px');
    const extension = slug === 'nam' ? '.nam' : slug === 'ir' ? '.wav' : '';
    assert.deepEqual(renames.pop(), label === 'Archive'
      ? { pathname: '/api/storage/archive/rename', data: { archive: archives[0].name, name: 'Renamed example' } }
      : { pathname: '/api/files/rename', data: {
        category: slug === 'recordings' ? 'recordings' : 'data',
        path: slug === 'recordings' ? recordings[0].path : assets(slug)[0].path,
        name: `Renamed example${extension}`,
      } });
  }
  const loop = [
    ['Archives', 'Archive Library'],
    ['NAM', 'NAM Library'],
    ['IR', 'IR Library'],
    ['Tracks', 'Recordings Library'],
  ];
  await page.getByRole('main', { name: 'Recordings Library' }).getByRole('searchbox').tap();
  await keyboard.waitFor();
  for (const [destination, title] of loop) {
    await page.getByRole('button', { name: `Next library: ${destination}` }).tap();
    await page.getByRole('main', { name: title }).waitFor();
  }
  await keyboard.waitFor({ state: 'hidden' });
  for (const [destination, title] of [loop[2], loop[1], loop[0], loop[3]]) {
    await page.getByRole('button', { name: `Previous library: ${destination}` }).tap();
    await page.getByRole('main', { name: title }).waitFor();
  }
  await groups.getByRole('button', { name: 'Back', exact: true }).tap();
  await page.getByRole('main', { name: 'Archive Library' }).waitFor();

  console.log('File libraries passed layout, search, sorting, scrolling, selection, navigation, and on-screen keyboard checks.');
} finally {
  await browser?.close();
  await new Promise(resolve => server.close(resolve));
}
