// Build first with npm run build. Device actions are mocked.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { createServer } from 'node:http';
import { mkdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '../../../houston/ui/node_modules/playwright');
const server = createServer(async (request, response) => {
  try {
    const pathname = new URL(request.url, 'http://localhost').pathname;
    const filename = new URL('../dist' + (pathname === '/' ? '/index.html' : pathname), import.meta.url);
    const content = await readFile(filename);
    response.setHeader('Content-Type', pathname.endsWith('.js') ? 'text/javascript' : pathname.endsWith('.css') ? 'text/css' : pathname.endsWith('.svg') ? 'image/svg+xml' : pathname === '/' ? 'text/html' : 'application/octet-stream');
    response.end(content);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
let browser;
try {
  const screenshotDirectory = process.env.HOUSTON_SCREENSHOT_DIR;
  if (screenshotDirectory) await mkdir(screenshotDirectory, { recursive: true });
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN, args: ['--no-sandbox'] });
  for (const width of [1560, 1280, 1101, 1024, 780, 681, 680, 320]) {
    const page = await browser.newPage({ viewport: { width, height: width === 780 ? 360 : width === 1024 ? 600 : 720 }, hasTouch: true });
    const writes = [];
    const packageActions = [];
    const toneRequests = [];
    let anotherPackageInstalled = false;
    let usbActive = false;
    let wifiConnected = width !== 1560;
    let firmwareRequired = false;
    let houstonLaunchReply;
    let houstonStage = { available: false };
    await page.route('**/api/**', async route => {
      const request = route.request();
      const pathname = new URL(request.url()).pathname;
      if (['/api/system/power', '/api/package-session/start', '/api/apps/houston/launch'].includes(pathname)
        || pathname.startsWith('/api/usb-transfer/')) writes.push(pathname);
      if (pathname === '/api/package-session/start') {
        const { key, action } = request.postDataJSON();
        packageActions.push(action);
        if (key === 'another' && action === 'install') anotherPackageInstalled = true;
        if (key === 'another' && action === 'remove') anotherPackageInstalled = false;
      }
      if (pathname === '/api/usb-transfer/enable') usbActive = true;
      if (pathname === '/api/usb-transfer/disable') usbActive = false;
      const usb = { mode: usbActive ? 'usb' : 'local', installed: true, available: !usbActive, localMounted: !usbActive };
      if (['/api/websites/tone-3000/open'].includes(pathname)) toneRequests.push(pathname);
      if (pathname === '/api/websites/tone-3000/open') {
        await route.fulfill({ status: 409, json: { ok: false, offline: true, message: 'Test Wi-Fi offline' } });
        return;
      }
      const results = {
        '/api/catalog': { version: 'test', instanceId: 'test', apps: [{ appId: 'houston', title: 'Houston', installed: true }, { appId: 'other', title: 'Other app', installed: true, standard: true }], websites: [
          { websiteId: 'first', title: 'First website', description: 'Test site', url: 'https://example.com' },
          { websiteId: 'second', title: 'Second website', description: 'Test site', url: 'https://example.org' },
          { websiteId: 'tone-3000', title: 'TONE3000', description: 'Browse captures', url: 'https://www.tone3000.com/' },
        ] },
        '/api/packages': { packages: [
          { key: 'calculator', title: 'Calculator', installed: true, actions: ['launch'], notes: [] },
          { key: 'test', title: 'Test Package', description: 'An installed package', installed: true, actions: ['launch', 'update', 'remove'], notes: ['Open AppMan to configure the package.'] },
          { key: 'another', title: 'Another Package', description: 'An optional package', installed: anotherPackageInstalled, actions: ['install', 'launch', 'remove'], notes: [] },
        ] },
        '/api/package-session/start': { sessionId: 'package-test' },
        '/api/package-session/poll': { data: 'RG9uZQ==', next: 4, exited: true, exitCode: 0 },
        '/api/usb-transfer': { usb },
        '/api/usb-transfer/enable': { usb },
        '/api/usb-transfer/disable': { usb },
        '/api/apps/houston/loading-status': houstonStage,
        '/api/apps/houston/launch': { ok: false, message: 'Mock Houston launch request received.' },
        '/api/wifi': { status: { connected: wifiConnected }, networks: [] },
        '/api/wifi/status': { connected: wifiConnected, message: wifiConnected ? 'Connected: Test network' : 'Not connected' },
        '/api/updates/online': { online: { state: 'idle', active: false } },
        '/api/updates/bundles': { bundles: [] },
        '/api/files': { entries: [] },
        '/api/storage/archives': { archives: [], usb },
        '/api/files/audio-library': { entries: [] },
        '/api/files/samples': { entries: [], message: '', errors: [] },
        '/api/files/samples/import': { entries: [{ name: 'Test.wav', modifiedAt: '2026-12-15' }], message: '1 ready in Samples.', errors: [] },
        '/api/files/storage': { usb, trashSize: 0, userVolume: { total: 100, used: 30, available: 70, categories: [] }, dataPartition: { total: 100, used: 30, available: 70, categories: [] } },
        '/api/updates/status': { update: { state: 'idle', firmware: {
          state: firmwareRequired ? 'required' : 'idle', required: firmwareRequired, available: true, details: [],
        } } },
        '/api/system/audio-buffer': { available: true, activeFrames: 32, selectedFrames: 32, restartRequired: false },
        '/api/system/power': { ok: false, isRunning: false, message: 'Mock shutdown request received.' },
      };
      if (pathname === '/api/apps/houston/launch') {
        const json = houstonLaunchReply ? await houstonLaunchReply : results[pathname];
        await route.fulfill({ status: json.ok ? 200 : 400, json });
        return;
      }
      await route.fulfill({ json: { ok: true, ...results[pathname] } });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    const groups = page.getByRole('navigation', { name: 'Launchpad sections' });
    const pages = group => page.getByRole('navigation', { name: group + ' pages' });
    const title = page.locator('.top-nav-title');
    const back = groups.getByRole('button', { name: 'Back', exact: true });
    const home = groups.getByRole('button', { name: 'Home', exact: true });
    const activeSlide = page.locator('.carousel-cell[data-active="true"] h2');
    const shortcuts = page.getByRole('navigation', { name: 'Device shortcuts' });
    const checkLayout = async () => {
      const layout = await page.locator('.top-nav').evaluate(toolbar => {
        const nav = toolbar.getBoundingClientRect();
        const titleElement = toolbar.querySelector('.top-nav-title');
        const title = titleElement.getBoundingClientRect();
        return {
          centerOffset: title.left + title.width / 2 - (nav.left + nav.width / 2),
          titleFits: titleElement.scrollWidth <= titleElement.clientWidth + 1 && titleElement.scrollHeight <= titleElement.clientHeight + 1,
          buttons: [...toolbar.querySelectorAll('.nav-button')].map(button => {
            const rect = button.getBoundingClientRect();
            const glyph = button.querySelector('svg, img')?.getBoundingClientRect();
            const styles = getComputedStyle(button);
            return {
              glyphSize: glyph?.width,
              glyphOffset: glyph && (glyph.left + glyph.right - rect.left - rect.right) / 2,
              hasSeparator: parseFloat(styles.borderLeftWidth) > 0 || parseFloat(styles.borderRightWidth) > 0,
              glyphFits: !glyph || (glyph.left >= rect.left && glyph.right <= rect.right && glyph.top >= rect.top && glyph.bottom <= rect.bottom),
              name: button.getAttribute('aria-label') ?? button.textContent,
              left: rect.left, right: rect.right, navRight: nav.right,
              scrollWidth: button.scrollWidth, clientWidth: button.clientWidth,
              width: rect.width,
              height: rect.height,
              visible: rect.left >= nav.left && rect.right <= nav.right && button.scrollWidth <= button.clientWidth + 1 && button.scrollHeight <= button.clientHeight + 1,
            };
          }),
        };
      });
      assert.ok(Math.abs(layout.centerOffset) < 0.1, `Title is off-centre at ${width}px`);
      assert.ok(layout.titleFits, `Title is clipped at ${width}px`);
      assert.equal(layout.buttons.length, 10);
      assert.equal(layout.buttons.filter(button => button.glyphSize !== undefined).length, 10);
      const buttonWidth = width <= 760 ? Math.min(100, width / 5)
        : Math.min(100, Math.max(44, (width - Math.min(380, Math.max(180, width * 0.28))) / 10));
      for (const [index, button] of layout.buttons.entries()) {
        const edgePadding = width > 760 && (index === 0 || index === 9) ? 20 : 0;
        assert.ok(button.visible && button.width >= 44 && button.height >= 44, `Button clipped or too small at ${width}px: ${JSON.stringify(button)}`);
        assert.ok(button.width > button.height && !button.hasSeparator && button.glyphFits,
          `Button geometry differs at ${width}px: ${JSON.stringify(button)}`);
        assert.ok(Math.abs(button.width - buttonWidth - edgePadding) < 0.1, `Unexpected width for ${button.name} at ${width}px`);
        const glyphOffset = index === 9 ? -edgePadding / 2 : edgePadding / 2;
        assert.ok(Math.abs(button.glyphOffset - glyphOffset) < 0.1, `Unexpected icon position for ${button.name} at ${width}px`);
        if (button.glyphSize !== undefined) assert.ok(button.glyphSize >= 27);
      }
    };
    const checkTiles = async (group, names) => {
      assert.deepEqual(await pages(group).getByRole('button').evaluateAll(buttons => buttons.map(button => button.getAttribute('aria-label'))), names);
      assert.ok(await pages(group).evaluate(nav => {
        const region = nav.closest('main');
        const padding = getComputedStyle(region);
        const subtitles = [...nav.querySelectorAll('.category-choice-description')];
        return nav.offsetHeight >= region.clientHeight - parseFloat(padding.paddingTop) - parseFloat(padding.paddingBottom) - 1
          && subtitles.length === nav.querySelectorAll(':scope > .category-choice').length
          && subtitles.every(subtitle => subtitle.textContent.endsWith('.') && subtitle.scrollWidth <= subtitle.clientWidth + 1);
      }), `Tiles or subtitles do not fit the ${group} page at ${width}px`);
    };
    await groups.waitFor();
    assert.deepEqual(await groups.getByRole('button').evaluateAll(buttons => buttons.map(button => button.getAttribute('aria-label'))),
      ['Back', 'Home', 'Apps', 'Files', 'System']);
    assert.equal(await title.textContent(), 'Apps');
    await title.getByRole('button').evaluate(button => { for (let i = 0; i < 10; i++) button.click(); });
    assert.equal(await page.locator('.conversion-page').count(), 0);
    assert.equal(await back.isDisabled(), true);
    assert.equal(await activeSlide.textContent(), 'Houston');
    await page.keyboard.press('5');
    assert.equal(await activeSlide.textContent(), 'Other app');
    await home.tap();
    assert.equal(await activeSlide.textContent(), 'Houston');
    assert.equal(await back.isDisabled(), true);
    const traversal = page.getByRole('navigation', { name: 'Carousel traversal' });
    const previous = traversal.getByRole('button', { name: 'Previous Item' });
    const next = traversal.getByRole('button', { name: 'Next Item' });
    assert.equal(await previous.count(), 0);
    const checkCorner = async (button, side) => {
      assert.ok(await button.evaluate((element, side) => {
        const bounds = element.getBoundingClientRect();
        const styles = getComputedStyle(element);
        return styles.backgroundColor === 'rgb(241, 80, 37)' && bounds.bottom === innerHeight &&
          bounds.height === Math.min(152, Math.max(88, innerHeight * 0.2)) && bounds.width === bounds.height &&
          (side === 'right' ? bounds.right === innerWidth && styles.borderTopLeftRadius === '100%'
            : bounds.left === 0 && styles.borderTopRightRadius === '100%');
      }, side), `Invalid ${side} corner button at ${width}px`);
    };
    await checkCorner(next, 'right');

    const namImport = page.getByRole('button', { name: 'Import NAM files' });
    const irImport = page.getByRole('button', { name: 'Import IR files' });
    const flow = page.getByRole('img', { name: 'Houston signal flow diagram' });
    await flow.evaluate(img => img.decode());
    await page.locator('.carousel').evaluate(carousel =>
      Promise.allSettled(carousel.getAnimations({ subtree: true }).map(animation => animation.finished)));
    assert.deepEqual(await flow.evaluate(img => [img.naturalWidth, img.naturalHeight]), [930, 386]);
    const importLayout = await page.locator('.houston-import-actions').evaluate(actions => {
      const card = actions.closest('main').querySelector('.launch-tile--houston');
      const cardRect = card.getBoundingClientRect();
      const importRect = actions.getBoundingClientRect();
      const logo = card.querySelector('.houston-brand-icon');
      const version = card.querySelector('.slide-version-pill');
      const heading = card.querySelector('.tile-copy h2');
      const title = heading.getBoundingClientRect();
      const logoRect = logo.getBoundingClientRect();
      const versionRect = version.getBoundingClientRect();
      const cardStyle = getComputedStyle(card);
      const signalChain = card.querySelector('.houston-signal-chain');
      const diagram = signalChain.getBoundingClientRect();
      const play = card.querySelector('.tile-run-action button');
      const otherPlay = card.closest('.carousel-track').querySelector('button[aria-label="Run Other app"]');
      const playStyle = getComputedStyle(play);
      const otherStyle = getComputedStyle(otherPlay);
      const imageStyle = getComputedStyle(signalChain);
      const padding = parseFloat(getComputedStyle(card).paddingLeft);
      const diagramWidth = Math.min(33 * parseFloat(getComputedStyle(document.documentElement).fontSize),
        (card.clientWidth - 2 * padding) * 0.72);
      const buttons = [...actions.querySelectorAll('.houston-import-button')];
      const [nam, ir] = buttons.map(button => button.getBoundingClientRect());
      const shortcuts = [...actions.querySelectorAll('button')];
      const scaledBounds = shortcuts.map(button => button.getBoundingClientRect());
      actions.style.transform = 'none';
      const originalBounds = shortcuts.map(button => button.getBoundingClientRect());
      actions.style.removeProperty('transform');
      const chipInset = padding + parseFloat(cardStyle.borderLeftWidth);
      const imageScale = Math.min(diagram.width / signalChain.naturalWidth, diagram.height / signalChain.naturalHeight);
      const imageWidth = signalChain.naturalWidth * imageScale;
      const imageHeight = signalChain.naturalHeight * imageScale;
      const paintedDiagram = new DOMRect(diagram.left + (diagram.width - imageWidth) / 2,
        diagram.top + (diagram.height - imageHeight) / 2, imageWidth, imageHeight);
      const touches = rect => rect.left < importRect.right && rect.right > importRect.left &&
        rect.top < importRect.bottom && rect.bottom > importRect.top;
      const playBounds = play.getBoundingClientRect();
      const playIsReachable = [playBounds.left + 12, playBounds.right - 12].every(x =>
        play.contains(document.elementFromPoint(x, playBounds.top + playBounds.height / 2)));
      const coloursMatch = buttons.every(button => {
        const styles = getComputedStyle(button);
        return styles.backgroundColor === 'rgb(241, 80, 37)' && styles.color === 'rgb(18, 18, 18)';
      });
      return {
        screenCorner: importRect.left === 20 && innerHeight - importRect.bottom === 20,
        overlaysCard: importRect.right > cardRect.left && importRect.top < cardRect.bottom,
        chipAlignment: [logoRect.left - cardRect.left, logoRect.top - cardRect.top,
          cardRect.right - versionRect.right, versionRect.top - cardRect.top].every(inset => Math.abs(inset - chipInset) < 1),
        chipRadii: [logo, version].every(chip =>
          Math.abs(parseFloat(getComputedStyle(chip).borderTopLeftRadius) + chipInset - parseFloat(cardStyle.borderTopLeftRadius)) < 1),
        desktopMatch: innerWidth !== 1560 || (nam.width > 92 && ir.width > 92),
        scaledButtons: scaledBounds.every((rect, index) =>
          Math.abs(rect.width - 1.5 * originalBounds[index].width) < 1 &&
          Math.abs(rect.height - 1.5 * originalBounds[index].height) < 1),
        row: nam.right <= ir.left && nam.top === ir.top,
        square: [nam, ir].every(rect => Math.abs(rect.width - rect.height) < 1),
        clear: ![paintedDiagram, playBounds].some(touches) && playIsReachable,
        centered: Math.abs((cardRect.left + cardRect.right) / 2 - (diagram.left + diagram.right) / 2) < 1,
        titleBesideLogo: getComputedStyle(heading).textAlign === 'left' &&
          Math.abs(title.left - logoRect.right - parseFloat(cardStyle.columnGap)) < 1 &&
          Math.abs((title.top + title.bottom) / 2 - (logoRect.top + logoRect.bottom) / 2) < 1 &&
          title.right <= versionRect.left,
        largerDiagram: Math.abs(parseFloat(imageStyle.width) - diagramWidth) < 1,
        unframedDiagram: imageStyle.borderTopWidth === '0px' && imageStyle.paddingTop === '0px' &&
          imageStyle.filter === 'none' && imageStyle.backgroundColor === 'rgba(0, 0, 0, 0)',
        matchingPlay: playStyle.borderRadius === otherStyle.borderRadius && playStyle.backgroundColor === otherStyle.backgroundColor &&
          play.getBoundingClientRect().width > play.getBoundingClientRect().height,
        glyphs: coloursMatch && buttons.every(button => button.querySelector('svg')) &&
          buttons.map(button => button.textContent.trim()).join(',') === 'NAM,IR',
      };
    });
    assert.ok(Object.values(importLayout).every(Boolean), `Unexpected Houston import layout at ${width}px: ${JSON.stringify(importLayout)}`);
    const verifyOverlayLayout = async () => {
      assert.ok(await page.locator('.content-frame').evaluate(frame => {
        const controls = [...frame.querySelectorAll('.carousel-navigation, .houston-import-actions')];
        const content = [...frame.querySelectorAll('main, .carousel, .houston-signal-chain')];
        const original = content.map(item => item.getBoundingClientRect().toJSON());
        controls.forEach(control => { control.style.display = 'none'; });
        const withoutControls = content.map(item => item.getBoundingClientRect().toJSON());
        controls.forEach(control => control.style.removeProperty('display'));
        return JSON.stringify(original) === JSON.stringify(withoutControls);
      }), `Overlay changed the page layout at ${width}px`);
    };
    await verifyOverlayLayout();
    const assertWizardFits = async wizard => {
      const layout = await wizard.evaluate(main => {
        const mainRect = main.getBoundingClientRect();
        const card = main.querySelector('.transfer-card').getBoundingClientRect();
        const action = main.querySelector('.transfer-card .media-button--primary');
        const button = action.getBoundingClientRect();
        const reminder = main.querySelector('.media-footnote').getBoundingClientRect();
        return {
          step: main.querySelector('.wizard-instruction').textContent,
          noScroll: main.scrollHeight <= main.clientHeight + 1 && reminder.bottom <= mainRect.bottom,
          scrollSize: [main.scrollHeight, main.clientHeight, reminder.bottom, mainRect.bottom, card.height],
          largeAction: button.height >= 112 && parseFloat(getComputedStyle(action).fontSize) >= 36,
          rightInset: card.right - button.right,
          bottomInset: card.bottom - button.bottom,
          noArt: !main.querySelector('.transfer-art'),
        };
      });
      assert.ok(layout.noScroll && layout.largeAction && layout.noArt
        && Math.abs(layout.rightInset) < 1 && Math.abs(layout.bottomInset) < 1,
      `Wizard layout at 1560×720: ${JSON.stringify(layout)}`);
    };
    const previewWizard = async (wizard, headings, testTouch = false) => {
      const touch = testTouch ? await page.context().newCDPSession(page) : null;
      const swipe = async direction => {
        const card = await wizard.locator('.transfer-card').boundingBox();
        const x = card.x + card.width * 0.55, y = card.y + card.height * 0.5;
        if (!touch) {
          await page.mouse.move(x, y);
          await page.mouse.down();
          await page.mouse.move(x - direction * 150, y, { steps: 5 });
          await page.mouse.up();
          return;
        }
        await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] });
        for (const offset of [20, 45, 90, 150]) {
          await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x - direction * offset, y }] });
        }
        await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      };
      await wizard.getByRole('heading', { name: headings[0] }).waitFor();
      await assertWizardFits(wizard);
      for (const heading of headings.slice(1)) {
        await swipe(1);
        await wizard.getByRole('heading', { name: heading }).waitFor();
        assert.equal(await wizard.locator('.transfer-card .media-button--primary').isDisabled(), true);
        await assertWizardFits(wizard);
      }
      for (const heading of headings.slice(0, -1).reverse()) {
        await swipe(-1);
        await wizard.getByRole('heading', { name: heading }).waitFor();
      }
      assert.equal(await wizard.locator('.transfer-steps button').first().getAttribute('aria-current'), 'step');
      await touch?.detach();
    };
    for (const [button, kind] of [[namImport, 'NAM'], [irImport, 'IR']]) {
      await button.tap();
      const wizard = page.getByRole('main', { name: `${kind} USB transfer` });
      const discover = kind === 'NAM' ? 'Find captures on TONE3000 or transfer files from your computer.'
        : 'Find impulse responses on TONE3000 or transfer files from your computer.';
      await wizard.getByRole('heading', { name: discover }).waitFor();
      assert.equal(await title.textContent(), `Import ${kind}`);
      if (width === 1560) {
        await previewWizard(wizard, [
          discover,
          'Connect Artemis to your computer with a USB-C data cable.',
          kind === 'NAM' ? 'Copy your unzipped .nam files into Imports/NAM on the ARTEMIS drive.'
            : 'Copy your unzipped .wav files into Imports/IR on the ARTEMIS drive.',
          'Eject ARTEMIS on your computer before finishing USB transfer.',
          kind === 'NAM' ? 'Open Houston to use your captures.' : 'Open Houston and select your impulse response.',
        ]);
        assert.deepEqual(writes, []);
      }
      await back.tap();
      assert.equal(await activeSlide.textContent(), 'Houston');
    }

    const toneShortcut = page.getByRole('button', { name: 'TONE3000', exact: true });
    await toneShortcut.locator('img').evaluate(img => img.decode());
    assert.ok(await toneShortcut.evaluate(button => {
      const rect = button.getBoundingClientRect();
      const [nam, ir] = [...button.parentElement.querySelectorAll('.houston-import-button')].map(item => item.getBoundingClientRect());
      const logo = button.querySelector('img');
      const verticalGap = nam.top - rect.bottom;
      const horizontalGap = ir.left - nam.right;
      return Math.abs(rect.left - nam.left) < 1 && Math.abs(rect.right - ir.right) < 1 &&
        verticalGap > 0 && Math.abs(verticalGap - horizontalGap) < 1 &&
        getComputedStyle(button).backgroundColor === 'rgb(0, 0, 0)' && logo.naturalWidth > 3 * logo.naturalHeight;
    }), `TONE3000 shortcut does not fit the Houston slide at ${width}px`);
    await toneShortcut.tap();
    assert.equal(await title.textContent(), 'TONE3000');
    const toneOptions = page.getByRole('main', { name: 'TONE3000 options' });
    const toneWebsite = toneOptions.getByRole('button', { name: 'Open TONE3000 website' });
    await toneWebsite.waitFor();
    assert.equal(await toneShortcut.count(), 0);
    if (width === 1560) {
      await toneWebsite.tap();
      await page.getByRole('alertdialog', { name: 'Connect to Wi-Fi' }).getByRole('button', { name: 'Not Now' }).tap();
      assert.deepEqual(toneRequests, ['/api/websites/tone-3000/open']);
    }
    await back.tap();
    assert.equal(await activeSlide.textContent(), 'Houston');

    for (const [pageTitle, slide] of [
      ['Apps', 'Other app'], ['Apps', 'Test Package'], ['Websites', 'First website'], ['Websites', 'Second website'],
      ['Packages', 'Another Package'], ['Files'], ['System'],
    ]) {
      await next.tap();
      assert.equal(await title.textContent(), pageTitle);
      if (slide) await activeSlide.filter({ hasText: slide }).waitFor();
      if (slide) assert.equal(await activeSlide.textContent(), slide);
      assert.equal(await page.locator('.houston-import-actions').count(), 0);
      await verifyOverlayLayout();
    }
    assert.equal(await next.count(), 0);
    await checkCorner(previous, 'left');
    for (const [pageTitle, slide] of [
      ['Files'], ['Packages', 'Another Package'], ['Websites', 'Second website'], ['Websites', 'First website'],
      ['Apps', 'Test Package'], ['Apps', 'Other app'], ['Apps', 'Houston'],
    ]) {
      await previous.tap();
      assert.equal(await title.textContent(), pageTitle);
      if (slide) await activeSlide.filter({ hasText: slide }).waitFor();
      if (slide) assert.equal(await activeSlide.textContent(), slide);
    }
    assert.equal(await previous.count(), 0);
    assert.equal(await page.locator('.houston-import-actions').count(), 1);
    if (width === 1560) {
      await next.tap();
      await next.tap();
      const carousel = await page.locator('.carousel').boundingBox();
      const x = carousel.x + carousel.width * 0.55;
      const y = carousel.y + carousel.height * 0.45;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x - 180, y, { steps: 5 });
      await page.mouse.up();
      assert.equal(await activeSlide.textContent(), 'First website');
      await home.tap();
      assert.equal(await activeSlide.textContent(), 'Houston');
    }
    await checkLayout();
    if (width === 1560) {
      const disconnected = shortcuts.getByRole('button', { name: /^Wi-Fi Disconnected/ });
      await disconnected.waitFor();
      assert.equal(await disconnected.getAttribute('data-tone'), 'red');
      wifiConnected = true;
    }
    const connected = shortcuts.getByRole('button', { name: /^Wi-Fi Connected/ });
    await connected.waitFor();
    assert.equal(await connected.getAttribute('data-tone'), 'green');
    assert.deepEqual(await shortcuts.getByRole('button').evaluateAll(buttons => buttons.map(button => button.getAttribute('aria-label'))),
      ['Enable USB Transfer', 'Wi-Fi Connected. Open Wi-Fi settings', 'Open Houston', 'Open Wi-Fi Updates', 'Power Options']);
    const houstonLogo = shortcuts.getByRole('button', { name: 'Open Houston' }).locator('img');
    assert.equal(await houstonLogo.getAttribute('src'), await page.locator('.houston-brand-icon').getAttribute('src'));
    assert.equal(await houstonLogo.evaluate(img => getComputedStyle(img).backgroundColor), 'rgba(0, 0, 0, 0)');
    await groups.getByRole('button', { name: 'Apps', exact: true }).tap();
    assert.equal(await title.textContent(), 'Apps');
    await checkTiles('Apps', ['Apps', 'Websites', 'Packages']);
    await checkLayout();
    await page.keyboard.press('5');
    await page.keyboard.press('4');
    assert.equal(await title.textContent(), 'Websites');
    await back.tap();
    assert.equal(await title.textContent(), 'Apps');
    await pages('Apps').getByRole('button', { name: 'Packages' }).tap();
    assert.equal(await title.textContent(), 'Packages');
    await activeSlide.filter({ hasText: 'Another Package' }).waitFor();
    const packageCarousel = page.getByRole('region', { name: 'AppMan Packages' });
    assert.deepEqual(await packageCarousel.getByRole('heading').allTextContents(), ['Another Package']);
    await packageCarousel.getByRole('button', { name: 'Clean Up', exact: true }).click();
    await page.getByRole('alertdialog', { name: 'Clean Up Another Package?' }).getByRole('button', { name: 'Cancel' }).tap();
    assert.deepEqual(writes, []);
    await page.keyboard.press('4');
    const session = page.getByRole('dialog', { name: 'Another Package' });
    await session.getByText('Completed', { exact: true }).waitFor();
    assert.deepEqual(packageActions, ['install']);
    await session.getByRole('button', { name: 'Close terminal' }).tap();
    assert.equal(await title.textContent(), 'Packages');
    await page.getByText('All packages are installed.').waitFor();
    await home.tap();
    for (const slide of ['Other app', 'Test Package', 'Another Package']) {
      await next.tap();
      assert.equal(await activeSlide.textContent(), slide);
    }
    await previous.tap();
    const installedTile = page.locator('.carousel-cell[data-active="true"] .package-card');
    await installedTile.getByText('Open AppMan to configure the package.').waitFor();
    assert.deepEqual((await installedTile.getByRole('button').allTextContents()).map(label => label.trim()), ['Remove', 'Launch', 'Update']);
    assert.ok(await installedTile.locator('.package-actions').evaluate(actions => {
      const row = actions.getBoundingClientRect();
      const [remove, launch, update] = [...actions.children].map(button => button.getBoundingClientRect());
      return remove.left === row.left && update.right === row.right
        && Math.abs(launch.left + launch.right - row.left - row.right) < 1
        && launch.height >= 48
        && Math.abs(launch.width * 3 + 2 * parseFloat(getComputedStyle(actions).columnGap) - row.width) < 1;
    }), `Package actions or footer are misaligned at ${width}px`);
    await installedTile.getByRole('button', { name: 'Remove', exact: true }).click();
    await page.getByRole('alertdialog', { name: 'Remove Test Package?' }).getByRole('button', { name: 'Cancel' }).tap();
    await groups.getByRole('button', { name: 'Files' }).tap();
    assert.equal(await title.textContent(), 'Files');
    await pages('Files').getByRole('button', { name: 'Storage', exact: true }).waitFor();
    assert.ok(await pages('Files').locator('.category-choice').evaluateAll(tiles => tiles.every(tile => {
      const bounds = tile.getBoundingClientRect();
      const icon = tile.querySelector('.category-choice-icon').getBoundingClientRect();
      const styles = getComputedStyle(tile);
      return [styles.paddingTop, styles.paddingRight, styles.paddingBottom, styles.paddingLeft].every(value => parseFloat(value) <= 10)
        && Math.abs(icon.left - bounds.left - parseFloat(styles.paddingLeft) - parseFloat(styles.borderLeftWidth)) < 1
        && Math.abs(icon.top - bounds.top - parseFloat(styles.paddingTop) - parseFloat(styles.borderTopWidth)) < 1;
    })), `Files tile padding or icon position is incorrect at ${width}px`);
    for (const [label, alignment] of [['NAM', 'end'], ['IR', 'center'], ['Tracks', 'start']]) {
      const tile = pages('Files').getByRole('group', { name: label, exact: true });
      const manageButton = tile.getByRole('button', { name: `${label} Library` });
      assert.ok(await manageButton.evaluate((button, alignment) => {
        const tile = button.parentElement;
        const bounds = tile.getBoundingClientRect();
        const action = button.getBoundingClientRect();
        const styles = getComputedStyle(tile);
        const buttonStyles = getComputedStyle(button);
        const leftInset = action.left - bounds.left - parseFloat(styles.paddingLeft) - parseFloat(styles.borderLeftWidth);
        const rightInset = bounds.right - action.right - parseFloat(styles.paddingRight) - parseFloat(styles.borderRightWidth);
        const alignmentOffset = { start: leftInset, center: leftInset - rightInset, end: rightInset };
        return Math.abs(alignmentOffset[alignment]) < 1
          && button.textContent.trim() === 'Manage'
          && buttonStyles.borderTopColor === buttonStyles.color
          && buttonStyles.color === getComputedStyle(button.querySelector('svg')).stroke
          && Math.abs(bounds.bottom - action.bottom - parseFloat(styles.paddingBottom)
            - parseFloat(styles.borderBottomWidth) - parseFloat(buttonStyles.marginBottom)) < 1;
      }, alignment), `${label} Manage button styling is incorrect at ${width}px`);
    }
    await checkLayout();
    if (width === 1560) {
      await pages('Files').getByRole('button', { name: 'Tracks Library' }).tap();
      await page.getByRole('button', { name: 'Samples', exact: true }).tap();
      await page.getByText('Add Your First Sample').waitFor();
      await page.getByRole('button', { name: 'Import Samples', exact: true }).tap();
      await page.getByText('1 ready in Samples.').tap();
      await page.getByText('Test.wav', { exact: true }).waitFor();
      await page.getByRole('button', { name: 'Recordings', exact: true }).tap();
      await back.tap();
    }
    await pages('Files').getByRole('button', { name: 'Import NAM', exact: true }).tap();
    assert.equal(await title.textContent(), 'Import NAM');
    assert.equal(await pages('Files').count(), 0);
    await home.tap();
    assert.equal(await activeSlide.textContent(), 'Houston');
    await back.tap();
    assert.equal(await title.textContent(), 'Import NAM');
    await back.tap();
    assert.equal(await title.textContent(), 'Files');
    await groups.getByRole('button', { name: 'System' }).tap();
    assert.equal(await title.textContent(), 'System');
    await checkTiles('System', ['Updates', 'Open USB Updates', 'Wi-Fi', 'System']);
    await checkLayout();
    const usbUpdates = page.getByRole('main', { name: 'USB updates' });
    const wifiUpdates = page.getByRole('main', { name: 'Wi-Fi updates' });
    await pages('System').getByRole('button', { name: 'Updates', exact: true }).tap();
    await wifiUpdates.waitFor();
    await back.tap();
    await pages('System').getByRole('button', { name: 'Open USB Updates' }).tap();
    await usbUpdates.waitFor();
    if (width === 1560) {
      await previewWizard(usbUpdates, [
        'No saved bundles to delete.',
        'Connect Artemis to your computer with a USB data cable.',
        'Copy the new .raucb bundle into Updates on the ARTEMIS drive.',
        'Eject ARTEMIS on your computer before finishing USB transfer.', 'Install the saved update when you’re ready.',
      ]);
    }
    const update = shortcuts.getByRole('button', { name: 'Open Wi-Fi Updates' });
    await update.tap();
    await wifiUpdates.waitFor();
    if (width === 1560) {
      await previewWizard(wifiUpdates, [
        'Connect Artemis to Wi-Fi, then check for updates.',
        'Delete Old Update Bundle?',
        'Keep Artemis connected to Wi-Fi during the download.', 'Install the downloaded update when you’re ready.',
      ]);
      assert.deepEqual(writes, ['/api/package-session/start']);
    }
    await back.tap();
    await usbUpdates.waitFor();
    await update.tap();
    await connected.tap();
    await back.tap();
    await wifiUpdates.waitFor();
    await connected.tap();
    assert.equal(await title.textContent(), 'Wi-Fi');
    await checkLayout();
    await title.getByRole('button').evaluate(button => {
      for (let tap = 0; tap < 10; tap++) button.click();
    });
    assert.equal(await page.getByRole('alertdialog').count(), 0);
    assert.equal(await title.textContent(), 'Wi-Fi');
    await shortcuts.getByRole('button', { name: 'Enable USB Transfer' }).tap();
    await page.getByRole('alertdialog', { name: 'Enable USB Data Transfer?' }).getByRole('button', { name: 'Enable Transfer' }).tap();
    await shortcuts.getByRole('button', { name: 'Finish USB Transfer' }).waitFor();
    assert.equal(await shortcuts.getByRole('button', { name: 'Finish USB Transfer' }).getAttribute('aria-pressed'), 'true');
    assert.equal(await shortcuts.getByRole('button', { name: 'Open Houston' }).isDisabled(), true);
    await shortcuts.getByRole('button', { name: 'Finish USB Transfer' }).tap();
    await page.getByRole('alertdialog', { name: 'Finish USB Data Transfer?' }).getByRole('button', { name: 'Drive Ejected' }).tap();
    const play = page.getByRole('button', { name: 'Run Houston' });
    const assertHoustonStatus = async (message, screenshot) => {
      const liveStatus = play.locator('[role="status"]');
      const label = liveStatus.filter({ hasText: message });
      await label.waitFor({ timeout: 8000 }).catch(async error => {
        throw new Error(`Expected Houston status at ${width}px: ${message}. Current status: ${await liveStatus.allTextContents()}`, { cause: error });
      });
      assert.equal(await label.textContent(), message);
      assert.ok(await label.evaluate(element => {
        const button = element.closest('button').getBoundingClientRect();
        const text = document.createRange();
        text.selectNodeContents(element);
        return [...text.getClientRects()].every(rect =>
          rect.left >= button.left && rect.right <= button.right && rect.top >= button.top && rect.bottom <= button.bottom);
      }), `Houston status is clipped at ${width}px: ${message}`);
      if (screenshotDirectory && screenshot) {
        await page.screenshot({ path: join(screenshotDirectory, `${screenshot}.png`) });
      }
    };
    if (width === 780) {
      await page.reload();
      let finishLaunch;
      houstonLaunchReply = new Promise(resolve => { finishLaunch = resolve; });
      await assertHoustonStatus('Ready to Launch', '01-ready');
      await play.tap();
      await assertHoustonStatus('Starting Houston', '02-starting');
      assert.equal(await play.isDisabled(), true);
      const stages = [
        ['Checking motherboard firmware', 'Native ACP ping on the motherboard.', 'Checking Hardware', '03-hardware'],
        ['Starting audio server', 'Checking the JACK device and audio profile.', 'Starting Audio', '04-audio'],
        ['Starting amplifier engines', 'Waiting for both Guitarix connections.', 'Starting Effects', '05-effects'],
        ['Restoring saved effects', 'Preparing both virtual audio stacks.', 'Restoring Your Rig', '06-restore'],
        ['Connecting audio routes', 'Verifying the JACK signal path.', 'Connecting Your Rig', '07-routing'],
        ['Starting meter services', 'Launching pre/post meters.', 'Starting Meters', '08-meters'],
      ];
      for (const [message, detail, display, screenshot] of stages) {
        houstonStage = { available: true, message, detail, updatedAt: Date.now() / 1000 };
        await assertHoustonStatus(display, screenshot);
        assert.equal(await page.locator('.status-bar').count(), 0);
      }
      houstonStage = { ...houstonStage, dismissed: true };
      finishLaunch({ ok: true, message: 'Houston started successfully.' });
      await assertHoustonStatus('Houston Started', '09-started');
      houstonLaunchReply = undefined;
      await play.tap();
    } else {
      await shortcuts.getByRole('button', { name: 'Open Houston' }).tap();
      await page.getByText('Mock Houston launch request received.').waitFor();
      await home.tap();
    }
    await assertHoustonStatus('Unable to Launch Houston', width === 780 ? '10-failed' : undefined);
    assert.equal(await page.locator('.status-bar').count(), 0);
    if (width === 780) {
      firmwareRequired = true;
      const firmwareDialog = page.getByRole('dialog', { name: 'Firmware Update Required' });
      const skip = firmwareDialog.getByRole('button', { name: 'Skip for Now' });
      await skip.tap();
      await assertHoustonStatus('Firmware Update Required', '11-firmware-required');
      assert.equal(await page.locator('.status-bar').count(), 0);
      await play.tap();
      await skip.tap();
    }
    const power = shortcuts.getByRole('button', { name: 'Power Options' });
    await power.tap();
    const selector = page.getByRole('dialog', { name: 'Power Options' });
    assert.deepEqual(await selector.getByRole('button').allTextContents(), ['Shut Down', 'Restart', 'Restart Launchpad']);
    await page.keyboard.press('Escape');
    await selector.waitFor({ state: 'hidden' });
    for (const [choice, title] of [['Restart', 'Restart Artemis?'], ['Restart Launchpad', 'Restart Launchpad?']]) {
      await power.tap();
      await selector.getByRole('button', { name: choice, exact: true }).tap();
      await page.getByRole('alertdialog', { name: title }).getByRole('button', { name: 'Cancel' }).tap();
    }
    await power.tap();
    await selector.getByRole('button', { name: 'Shut Down' }).tap();
    const confirm = page.getByRole('alertdialog', { name: 'Shut Down Artemis?' });
    assert.equal(await confirm.getByRole('button', { name: 'Cancel' }).evaluate(button => document.activeElement === button), true);
    await page.keyboard.press('Escape');
    await confirm.waitFor({ state: 'hidden' });
    assert.deepEqual(writes, ['/api/package-session/start', '/api/usb-transfer/enable', '/api/usb-transfer/disable', '/api/apps/houston/launch',
      ...(width === 780 ? ['/api/apps/houston/launch'] : [])]);
    await power.tap();
    await selector.getByRole('button', { name: 'Shut Down' }).tap();
    await confirm.getByRole('button', { name: 'Shut Down', exact: true }).tap();
    await page.getByText('Mock shutdown request received.').waitFor();
    assert.equal(writes.at(-1), '/api/system/power');
    if (width === 1560) {
      await groups.getByRole('button', { name: 'Files' }).click();
      await pages('Files').getByRole('button', { name: 'Import Tracks', exact: true }).click();
      const wizard = page.getByRole('main', { name: 'Recordings USB transfer' });
      const copy = 'Copy loop folders from Recordings to your computer or add WAV files to Imports/Samples on the ARTEMIS drive.';
      const done = 'You can safely unplug the USB cable.';
      await previewWizard(wizard, [
        'Connect Artemis to your computer with a USB-C data cable.', copy,
        'Eject ARTEMIS on your computer before finishing USB transfer.', done,
      ], true);
      assert.equal(writes.at(-1), '/api/system/power');
      await wizard.getByRole('button', { name: 'Enable USB', exact: true }).click();
      await wizard.getByRole('heading', { name: copy }).waitFor();
      assert.equal(await shortcuts.getByRole('button', { name: 'Finish USB Transfer' }).getAttribute('aria-pressed'), 'true');
      await wizard.getByRole('button', { name: 'I’ve Finished Copying' }).click();
      await wizard.getByRole('switch', { name: 'Ejected' }).press('Space');
      await wizard.getByRole('button', { name: 'Finish USB Transfer', exact: true }).click();
      await wizard.getByRole('heading', { name: done }).waitFor();
      assert.equal(await shortcuts.getByRole('button', { name: 'Enable USB Transfer' }).getAttribute('aria-pressed'), 'false');
    }
    if (width === 1560) {
      const openStorage = async () => {
        await groups.getByRole('button', { name: 'Files' }).tap();
        await pages('Files').getByRole('button', { name: 'Storage', exact: true }).tap();
      };
      const enable = shortcuts.getByRole('button', { name: 'Enable USB Transfer' });
      const finish = shortcuts.getByRole('button', { name: 'Finish USB Transfer' });
      await openStorage();
      const volume = page.getByRole('button', { name: 'Artemis Data or Your Files' });
      assert.equal(await enable.isDisabled(), true);
      assert.ok(await enable.evaluate(button => Number(getComputedStyle(button).opacity) < 1));
      await volume.tap();
      assert.equal(await enable.isDisabled(), true);
      await page.getByRole('button', { name: 'Archives', exact: true }).tap();
      await page.getByRole('button', { name: 'Create', exact: true }).waitFor();
      assert.equal(await enable.isDisabled(), true);

      await home.tap();
      await enable.tap();
      await page.getByRole('button', { name: 'Enable Transfer', exact: true }).tap();
      await openStorage();
      const message = page.getByRole('heading', { name: 'Local Storage Is Not Available While USB Transfer Is Enabled' });
      await message.waitFor();
      assert.equal(await volume.count(), 0);
      assert.ok(await message.evaluate(heading => {
        const bounds = heading.getBoundingClientRect();
        const frame = heading.closest('.content-frame').getBoundingClientRect();
        return Math.abs(bounds.left + bounds.right - frame.left - frame.right) <= 2
          && Math.abs(bounds.top + bounds.bottom - frame.top - frame.bottom) <= 2;
      }));
      await finish.tap();
      await page.getByRole('button', { name: 'Drive Ejected' }).tap();
      await volume.waitFor();
      assert.equal(await enable.isDisabled(), true);

      for (const [title, update] of [
        ['Installing Update', { state: 'installing', active: true }],
        ['Updating Firmware', { state: 'idle', firmware: { active: true } }],
      ]) {
        await page.route('**/api/updates/status', route => route.fulfill({ json: { ok: true, update } }));
        await page.reload();
        const progress = page.getByRole('dialog', { name: title });
        await progress.waitFor();
        assert.equal(await progress.getByRole('button', { name: 'Skip for Now' }).count(), 0);
        await page.keyboard.press('Escape');
        assert.equal(await progress.isVisible(), true);
      }
    }
    await page.close();
  }
  console.log('Grouped navigation layout passed at all eight widths.');
} finally {
  await browser?.close();
  await new Promise(resolve => server.close(resolve));
}
