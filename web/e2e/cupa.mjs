// Cupa Faraonului in real browsers, one isolated context per phone, against a running server that
// has the demo pack active (see the quiz README on the server side). Never run it against production.
// live also needs demo_short.json loaded, as the second set to choose from.
// CUPA_DEMO_PACK is the path of that pack: this directory knows nothing about the server's layout.
//
//   node e2e/cupa.mjs full|live <base url> [screenshot dir]
//
// full: 8 phones play the whole set. live: 3 phones, real 3 s / 30 s timing and interruptions.
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync } from 'node:fs';
import process from 'node:process';
import { chromium } from 'playwright-core';

const [scenario, base, shots] = process.argv.slice(2);
const HOST = 'Gazda';
const GROUP_CODE = process.env.CUPA_GROUP_CODE;
const HOST_CODE = process.env.CUPA_HOST_CODE;
const URL_PATH = '/cupa-faraonului';
const SIZES = [[320, 568], [360, 740], [375, 667], [390, 844], [393, 852], [412, 915], [430, 932], [1280, 800]];
const pack = JSON.parse(readFileSync(process.env.CUPA_DEMO_PACK, 'utf8'));
const { questions } = pack;
const answers = questions.map((q) => q.correctDecimal);
const TOTAL = questions.length;

if (shots) mkdirSync(shots, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
const problems = [];
const log = (text) => console.log(`[${scenario}] ${text}`);

async function phone(name, size = [390, 844]) {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    viewport: { width: size[0], height: size[1] },
    hasTouch: size[0] < 768,
    locale: 'ro-RO',
  });
  const page = await context.newPage();
  page.on('pageerror', (error) => problems.push(`${name}: ${error.message}`));
  page.on('request', (request) => {
    const { origin, pathname } = new URL(request.url());
    if (origin !== new URL(base).origin && !request.url().startsWith('data:')) {
      problems.push(`${name}: external request ${request.url()}`);
    }
    if (pathname.startsWith('/api/') && !pathname.startsWith('/api/v1/cupa-faraonului/')) {
      problems.push(`${name}: Braindan request ${pathname}`);
    }
  });
  page.setDefaultTimeout(15_000);
  return { name, context, page };
}

const button = (p, name) =>
  p.page.getByRole('button', { name, exact: typeof name === 'string' });
const all = (phones, step) => Promise.all(phones.map(step));

async function shot(p, name) {
  const overflow = await p.page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  assert.equal(overflow, 0, `${p.name}: horizontal scroll on ${name}`);
  if (shots) await p.page.screenshot({ path: `${shots}/${scenario}-${name}.png` });
}

async function enter(p) {
  await p.page.goto(base + URL_PATH);
  await button(p, 'The Price Is Right').click();
  await p.page.getByLabel('Codul grupului').fill(GROUP_CODE);
  await button(p, 'Intra').click();
  await p.page.getByRole('heading', { name: 'Cine joaca?' }).waitFor();
}

async function sit(p) {
  await button(p, new RegExp(`^${p.name}`)).click();
  if (p.name === HOST) await p.page.getByLabel('Codul de gazda').fill(HOST_CODE);
  await button(p, `Continua ca ${p.name}`).click();
  await p.page.getByRole('heading', { name: `Esti ${p.name}` }).waitFor();
}

const prompt = (p, index) =>
  p.page.getByRole('heading', { name: new RegExp(`^Intrebare demo ${index}\\.`) });

async function answer(p, value) {
  await p.page.getByLabel(/^Estimarea ta/).fill(value);
  await button(p, 'Trimite estimarea').click();
}

const results = (p, index) =>
  p.page.getByText(`Raspuns corect / ${String(index).padStart(2, '0')} din ${TOTAL}`).waitFor();

async function advance(host, index) {
  await button(host, `Pregateste intrebarea ${index}`).click();
  await button(host, 'Porneste 3–2–1').click();
}

async function full() {
  const names = [HOST, 'Ana', 'Bob', 'Cati', 'Dan', 'Ema', 'Flo', 'Hugo'];
  const phones = await Promise.all(names.map((name, i) => phone(name, SIZES[i])));
  const [host, ana, bob, cati, dan] = phones;

  // The printed URL, with and without the final slash, for a brand-new visitor.
  await ana.page.goto(`${base}${URL_PATH}/`);
  await ana.page.getByRole('heading', { name: 'Cupa Faraonului' }).waitFor();
  await button(ana, 'The Price Is Right').waitFor();
  await ana.page.evaluate(() => document.fonts.ready);
  await shot(ana, '01-home');
  await button(ana, 'The Price Is Right').click();
  await ana.page.getByLabel('Codul grupului').fill('gresit');
  await button(ana, 'Intra').click();
  await ana.page.getByText('Codul nu este corect.').waitFor();

  await all(phones, enter);
  // Two phones confirm the same name at once: one gets it, the other an explanation.
  await all([ana, bob], (p) => button(p, /^Ana/).click());
  await all([ana, bob], (p) => button(p, 'Continua ca Ana').click());
  const winner = await Promise.race(
    [ana, bob].map((p) =>
      p.page.getByRole('heading', { name: 'Esti Ana' }).waitFor().then(() => p),
    ),
  );
  const loser = winner === ana ? bob : ana;
  await loser.page.getByText('Ana tocmai a fost ales pe alt telefon.').waitFor();
  await shot(loser, '02-name-taken');
  await button(winner, /aleg alt nume/).click();
  await winner.page.getByRole('heading', { name: 'Cine joaca?' }).waitFor();

  await button(host, /^Gazda/).click();
  await host.page.getByLabel('Codul de gazda').fill('nu-stiu-codul');
  await button(host, 'Continua ca Gazda').click();
  await host.page.getByText('Codul nu este corect.').waitFor();
  await host.page.getByLabel('Codul de gazda').fill('');
  await all(phones, sit);
  await host.page.getByText('8 din 8 conectati').waitFor();
  await shot(host, '03-lobby-host');
  await shot(ana, '03-lobby-player');
  assert.equal(await button(ana, 'Start proba').count(), 0);
  await button(host, 'Start proba').click();
  await host.page.getByText(`Pornesti „${pack.name}” pentru 8 jucatori?`).waitFor();
  await shot(host, '04-confirm');
  await button(host, 'Porneste 3–2–1').click();
  log('8 phones seated, started');

  for (let index = 1; index <= TOTAL; index += 1) {
    const awake = index === 3 ? phones.filter((p) => p !== dan) : phones;
    await all(awake, async (p) => {
      await p.page.getByText(`INTREBAREA ${String(index).padStart(2, '0')} / ${TOTAL}`).waitFor();
      assert.equal(await p.page.getByText(/Intrebare demo|Sursa demo|Indiciu/).count(), 0);
    });
    if (index === 1) {
      await shot(ana, '05-countdown');
      await dan.context.setOffline(false);
    }
    await all(awake, (p) => prompt(p, index).waitFor());
    if (index === 1) {
      await ana.page.getByText(questions[0].hintRo).waitFor();
      await shot(ana, '06-question');
      await ana.page.getByLabel(/^Estimarea ta/).fill('1.000');
      await ana.page.getByText('Ai scris 1, nu 1000.').waitFor();
      await ana.page.getByLabel(/^Estimarea ta/).fill('1e5');
      assert.equal(await button(ana, 'Trimite estimarea').isDisabled(), true);
      // With the keyboard taking half of a small phone, field and button stay visible.
      await ana.page.setViewportSize({ width: 360, height: 360 });
      await ana.page.getByLabel(/^Estimarea ta/).click();
      const box = await button(ana, 'Trimite estimarea').boundingBox();
      assert.ok(box.y + box.height <= 360, `send button hidden by the keyboard (${box.y})`);
      await shot(ana, '07-keyboard');
      await ana.page.setViewportSize({ width: 360, height: 740 });
    }
    if (index === 2) {
      // A refresh in the middle of a question keeps the seat, the question and the draft.
      await cati.page.getByLabel(/^Estimarea ta/).fill('7,5');
      await cati.page.reload();
      await prompt(cati, index).waitFor();
      assert.equal(await cati.page.getByLabel(/^Estimarea ta/).inputValue(), '7,5');
    }
    const correct = answers[index - 1].replace('.', ',');
    // The host and Ana are always exact, Bob misses by 100%, the others answer zero.
    await all(awake.filter((p) => p !== ana), (p) =>
      answer(p, p === host ? correct : p === bob ? String(Number(answers[index - 1]) * 2) : '0'),
    );
    if (index === 1) {
      await host.page.getByText('7 din 8 au raspuns').waitFor();
      await shot(host, '08-sent');
      assert.equal(await host.page.getByText('Raspuns corect').count(), 0);
    }
    await button(ana, 'Trimite estimarea').waitFor();
    await answer(ana, correct);
    await all(awake, (p) => results(p, index));
    if (index === 2) await dan.context.setOffline(true);
    if (index === 3) {
      await button(host, 'Intrebarea').click();
      assert.match(await host.page.getByRole('row', { name: /^Dan/ }).innerText(), /Fara raspuns/);
      await dan.context.setOffline(false);
      await results(dan, 3);
    }
    if (index === 4) {
      await shot(ana, '09-result');
      // Tapping twice, Enter and Escape never start a question.
      await button(host, 'Pregateste intrebarea 5').dblclick();
      await host.page.keyboard.press('Enter');
      const confirm = button(host, 'Porneste 3–2–1');
      assert.equal(await confirm.isDisabled(), true);
      await host.page.waitForTimeout(800);
      assert.equal(await confirm.evaluate((node) => node === document.activeElement), false);
      await host.page.keyboard.press('Enter');
      await shot(host, '10-next-dialog');
      await host.page.keyboard.press('Escape');
      await results(ana, 4);
    }
    const { round, roundTitleRo } = questions[index - 1];
    if (index === TOTAL || questions[index].round !== round) {
      await ana.page.getByText(`Runda ${round}: ${roundTitleRo}`).waitFor();
    }
    if (index === 10) {
      await shot(ana, '11-round');
      await shot(phones[7], '11-round-desktop');
    }
    if (index < TOTAL) await advance(host, index + 1);
  }

  await all(phones, (p) => p.page.getByRole('region', { name: 'Podium' }).waitFor());
  await shot(ana, '12-final');
  if (shots) await ana.page.screenshot({ path: `${shots}/full-13-final-page.png`, fullPage: true });
  assert.equal(await button(host, /Pregateste intrebarea/).count(), 0);
  await ana.page.reload();
  const table = ana.page.getByRole('table', { name: 'Clasament final' });
  await table.waitFor();
  const rows = (await table.locator('tbody tr').allInnerTexts()).map((r) => r.split(/\s+/));
  assert.deepEqual(rows.map((r) => r[0]), ['1', '1', '3', '3', '3', '3', '3', '3']);
  assert.deepEqual(rows[0].slice(2), [String(7 * TOTAL), String(TOTAL)]);

  // Opening the link anew offers to resume; a new game needs its own confirmation.
  await bob.page.evaluate(() => sessionStorage.clear());
  await bob.page.reload();
  await button(bob, /Reia ca Bob/).click();
  await bob.page.getByRole('region', { name: 'Podium' }).waitFor();
  assert.equal(await button(bob, 'Partida noua').count(), 0);

  // The host's phone dies on the podium: another one can still take over and open the next game.
  await host.context.clearCookies();
  await host.page.evaluate(() => sessionStorage.clear());
  await host.page.goto(base + URL_PATH);
  await button(host, 'The Price Is Right').click();
  await host.page.getByLabel('Codul grupului').fill(GROUP_CODE);
  await button(host, 'Intra').click();
  await button(host, 'Alege-ti numele').click();
  await button(host, /^Gazda/).click();
  await host.page.getByLabel('Codul de gazda').fill(HOST_CODE);
  await button(host, 'Continua ca Gazda').click();
  await button(host, 'Partida noua').click();
  await button(host, 'Deschide partida noua').click();
  await host.page.getByRole('heading', { name: 'Esti Gazda' }).waitFor();
  await bob.page.getByRole('heading', { name: 'Cine joaca?' }).waitFor();
}

async function live() {
  // A Braindan visitor still meets the login, and a guest session opens nothing there.
  const guest = await phone('guest');
  await enter(guest);
  for (const path of ['auth/me', 'captures', 'settings', 'activity', 'chat/sessions']) {
    const response = await guest.context.request.get(`${base}/api/v1/${path}`);
    assert.equal(response.status(), 401, `${path} must stay private`);
  }
  await guest.context.close();

  const [host, ana, bob] = await Promise.all([HOST, 'Ana', 'Bob'].map((n) => phone(n)));
  await all([host, ana, bob], enter);
  await all([host, ana, bob], sit);
  await host.page.getByText('3 din 8 conectati').waitFor();
  // Two sets are loaded: nothing is preselected, and only the host sees them.
  assert.equal(await button(host, 'Alege setul mai intai').isDisabled(), true);
  assert.equal(await ana.page.getByText('Ce set jucam?').count(), 0);
  await host.page.getByRole('radio', { name: /^Repetitie\s*26/ }).check();
  await shot(host, '00-choose-set');
  await button(host, 'Start proba').click();
  await host.page.getByText('Lipsesc: Cati, Dan, Ema, Flo, Hugo.').waitFor();
  await shot(host, '01-smaller-lot');

  const seen = (p, locator) => locator(p).waitFor().then(() => performance.now());
  const digits = (p) => p.page.getByRole('timer').getByText('3', { exact: true });
  const watching = all([host, ana, bob], (p) => seen(p, digits));
  const opening = all([host, ana, bob], (p) => seen(p, (q) => prompt(q, 1)));
  const confirm = button(host, /^Porneste fara Cati/);
  await confirm.click();
  const confirmed = performance.now();
  const countdowns = await watching;
  const opened = await opening;
  const spread = (times) => Math.max(...times) - Math.min(...times);
  log(`countdown reached all phones ${Math.round(Math.max(...countdowns) - confirmed)} ms after the tap`);
  log(`question opened ${Math.round(Math.min(...opened) - confirmed)} ms after the tap, spread ${Math.round(spread(opened))} ms`);
  assert.ok(Math.max(...countdowns) - confirmed < 1_000, 'events are not prompt');
  assert.ok(spread(opened) < 500, 'phones did not open together');

  // Bob's answer leaves, but its response is lost: the retry must end in one stored answer.
  let dropped = 0;
  await bob.page.route('**/answer', async (route) => {
    if (dropped > 0) return route.continue();
    dropped += 1;
    await route.fetch();
    return route.abort();
  });
  await answer(bob, '100');
  await bob.page.getByText('Trimis', { exact: true }).waitFor();
  assert.equal(dropped, 1);

  // Ana's phone dies after answering; another one takes the seat over once the host frees it.
  await answer(ana, '105');
  await ana.page.getByText('Trimis', { exact: true }).waitFor();
  await ana.context.close();
  const spare = await phone('Ana');
  await enter(spare);
  assert.equal(await button(spare, /^Ana/).isDisabled(), true);
  await button(host, 'Gazda').click();
  await host.page.getByRole('listitem').filter({ hasText: 'Ana' }).getByRole('button').click();
  await button(host, 'Sigur?').click();
  await button(host, 'Inchide').click();
  await button(spare, /^Ana Liber/).click();
  await button(spare, 'Continua ca Ana').click();
  await spare.page.getByText('105 km').waitFor();

  // The host vanishes: the question still ends by itself after 30 s, and then the game waits.
  await host.context.setOffline(true);
  await host.page.getByText('Reconectare…').waitFor();
  await shot(host, '02-reconnecting');
  await spare.page.getByText('Raspuns corect').waitFor({ timeout: 35_000 });
  const lasted = performance.now() - Math.min(...opened);
  log(`unanswered question closed ${Math.round(lasted)} ms after opening`);
  assert.ok(Math.abs(lasted - 30_000) < 1_000);
  await shot(spare, '03-timeout-result');
  await host.context.setOffline(false);
  await host.page.getByText('Fara raspuns').first().waitFor();
  await advance(host, 2);
  await all([host, spare, bob], (p) => prompt(p, 2).waitFor());

  // A poll that left before a command and lands after it must not move the screen backwards.
  await all([host, spare], (p) => answer(p, '2,5'));
  let held = false;
  await bob.page.route('**/snapshot', async (route) => {
    if (held) return route.continue();
    held = true;
    const old = await route.fetch();
    await answer(bob, '2,5');
    await results(bob, 2);
    await route.fulfill({ response: old });
    log('delayed an old poll until after the result');
  });
  await results(bob, 2);
  await bob.page.waitForTimeout(700);
  assert.equal(held, true);
  assert.equal(await bob.page.getByLabel(/^Estimarea ta/).count(), 0);

  // Bob logs out between questions (the first response is lost), and takes his seat back.
  let lostLogouts = 0;
  await bob.page.route('**/logout', async (route) => {
    if (lostLogouts > 0) return route.continue();
    lostLogouts += 1;
    await route.fetch();
    return route.abort();
  });
  await button(bob, 'Iesi').click();
  await bob.page.getByText('Raspunsurile si punctele raman').waitFor();
  await button(bob, 'Da, ies').click();
  await button(bob, 'The Price Is Right').waitFor();
  assert.equal(await bob.page.getByText('Reia ca').count(), 0);
  await enter(bob);
  await button(bob, /^Bob Liber/).click();
  await button(bob, 'Continua ca Bob').click();
  await results(bob, 2);
  log('logout with a lost response, then back in the same seat');

  // The host as well, and only the host code gives the seat back.
  await button(host, 'Iesi').click();
  await host.page.getByText('si de codul de gazda').waitFor();
  await shot(host, '03-logout-dialog');
  await button(host, 'Renunta').click();
  await button(host, 'Iesi').click();
  await button(host, 'Da, ies').click();
  await button(host, 'The Price Is Right').waitFor();
  await enter(host);
  await button(host, /^Gazda/).click();
  await host.page.getByLabel('Codul de gazda').fill(HOST_CODE);
  await button(host, 'Continua ca Gazda').click();
  await results(host, 2);

  // A phone whose session is gone is sent to the front page, and one correct code brings it back.
  await bob.context.clearCookies();
  await button(bob, 'The Price Is Right').click();
  await bob.page.getByLabel('Codul grupului').fill(GROUP_CODE);
  await button(bob, 'Intra').click();
  await bob.page.getByRole('heading', { name: 'Cine joaca?' }).waitFor();

  // The host starts over in the middle of a question: everyone lands in the lobby, still seated.
  await advance(host, 3);
  await all([host, spare], (p) => prompt(p, 3).waitFor());
  assert.equal(await button(spare, 'Gazda').count(), 0);
  await button(host, 'Gazda').click();
  await shot(host, '04-host-panel');
  await button(host, 'Reseteaza partida').click();
  await host.page.getByRole('heading', { name: 'Resetezi partida?' }).waitFor();
  await shot(host, '05-reset-dialog');
  await button(host, 'Renunta').click();
  await prompt(host, 3).waitFor();
  await button(host, 'Gazda').click();
  await button(host, 'Reseteaza partida').click();
  await button(host, 'Da, o luam de la capat').click();
  await all([host, spare], (p) =>
    p.page.getByRole('heading', { name: `Esti ${p.name}` }).waitFor(),
  );
  assert.equal(await host.page.getByRole('dialog').count(), 0);
  // This time the other set.
  await host.page.getByRole('radio', { name: /^Repetitie\s*26.*deja jucat/ }).waitFor();
  await host.page.getByRole('radio', { name: /^Repetitie scurta/ }).check();
  await shot(host, '06-other-set');
  await button(host, 'Start proba').click();
  await button(host, /^Porneste/).click();
  await spare.page.getByText('INTREBAREA 01 / 4').waitFor();
  await all([host, spare], (p) => prompt(p, 1).waitFor());
  assert.equal(await spare.page.getByLabel(/^Estimarea ta/).inputValue(), '');
  log('reset in the middle of question 3, then the other set started');
}

try {
  await { full, live }[scenario]();
  assert.deepEqual(problems, []);
  log('PASS');
} catch (error) {
  console.error(`[${scenario}] FAIL`, error, problems);
  process.exitCode = 1;
} finally {
  await browser.close();
}
