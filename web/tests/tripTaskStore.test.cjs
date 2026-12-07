const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');

const source = fs.readFileSync(path.join(__dirname, '../src/tripTaskStore.ts'), 'utf8');
const exportsObject = {};
new Function('exports', ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText)(exportsObject);
const { createTripTaskStore, TaskFailure } = exportsObject;

test('pending work survives a subscriber leaving and only its own scope sees the completion', async () => {
  const store = createTripTaskStore();
  const scope = 'user1/trip1';
  let finish;
  let calls = 0;
  const request = {
    key: 'recommendations', kind: 'recommendations', tab: 'places', isCurrent: () => true,
    run: () => { calls++; return new Promise(resolve => { finish = resolve; }); },
  };
  const unsubscribe = store.subscribe(() => {});
  const pending = store.start(scope, request);
  assert.equal(store.read(scope).tasks.get(request.key).pending, true);
  unsubscribe();
  await store.start(scope, request);
  assert.equal(calls, 1);
  const result = { tab: 'places', id: 17 };
  finish(result);
  await pending;
  assert.equal(store.read(scope).tasks.size, 0);
  assert.deepEqual(store.read(scope).unread, [result]);
  assert.equal(store.read('user1/trip2').notices.length, 0);
  assert.equal(store.read('user2/trip1').notices.length, 0);

  store.markViewed(scope, 'plan', new Set([17]));
  store.markViewed(scope, 'places', new Set([16]));
  assert.deepEqual(store.read(scope).unread, [result]);
  store.markViewed(scope, 'places', new Set([17]));
  assert.deepEqual(store.read(scope).unread, []);
  store.dismiss(scope, store.read(scope).notices[0].id);
  await store.start(scope, { ...request, run: async () => result });
  assert.equal(store.read(scope).notices.length, 0);
});

test('viewing the latest Places run clears superseded runs and preserves other unread results', async () => {
  const store = createTripTaskStore();
  const scope = 'user/trip';
  const complete = (tab, id) => store.start(scope, {
    key: tab, kind: tab === 'places' ? 'recommendations' : 'initialPlan', tab, isCurrent: () => true,
    run: async () => ({ tab, id }),
  });
  await complete('places', 1);
  await complete('places', 2);
  await complete('places', 3);
  await complete('plan', 1);
  await complete('plan', 2);

  store.markViewed(scope, 'places', new Set([2]));
  assert.deepEqual(store.read(scope).unread, [
    { tab: 'places', id: 3 }, { tab: 'plan', id: 1 }, { tab: 'plan', id: 2 },
  ]);
  store.markViewed(scope, 'places', new Set([4]));
  store.markViewed(scope, 'plan', new Set([2]));
  assert.deepEqual(store.read(scope).unread, [{ tab: 'plan', id: 1 }]);
});

test('notifications use the active tab at settlement and retain results and inline retries', async () => {
  const store = createTripTaskStore();
  const scope = 'user/trip';
  let activeTab = 'chat';
  const request = { key: 'recommendations', kind: 'recommendations', tab: 'places',
    isCurrent: () => true, isTabActive: tab => tab === activeTab };
  const result = { tab: 'places', id: 1 };
  const first = store.start(scope, { ...request, run: async () => result });
  activeTab = 'places';
  await first;
  assert.deepEqual(store.read(scope).notices, []);
  assert.deepEqual(store.read(scope).unread, [result]);

  const second = store.start(scope, { ...request, run: async () => ({ ...result, id: 2 }) });
  activeTab = 'chat';
  await second;
  assert.equal(store.read(scope).notices[0].result.id, 2);

  const error = new Error('timeout');
  const third = store.start(scope, { ...request, run: async () => { throw error; } });
  activeTab = 'places';
  await third;
  assert.equal(store.read(scope).notices.length, 1);
  assert.equal(store.read(scope).tasks.get(request.key).error, error);
  assert.equal(typeof store.read(scope).tasks.get(request.key).retry, 'function');
});

test('failures offer a scoped retry and never mark a result unread', async () => {
  const store = createTripTaskStore();
  const scope = 'user/trip';
  let current = true;
  let attempts = 0;
  const error = new Error('timeout');
  await store.start(scope, {
    key: 'generate', kind: 'alternativePlan', tab: 'plan', isCurrent: () => current,
    run: async () => { attempts++; throw error; },
  });
  const notice = store.read(scope).notices[0];
  assert.equal(notice.error, error);
  assert.deepEqual(store.read(scope).unread, []);
  current = false;
  notice.retry();
  assert.equal(attempts, 1);
  current = true;
  notice.retry();
  assert.equal(store.read(scope).tasks.get('generate').pending, true);
  assert.equal(store.read(scope).notices.length, 0);
  await Promise.resolve();
  assert.equal(attempts, 2);
  assert.equal(store.read(scope).notices.length, 1);
});

test('one-use actions return an editable retry draft and expired sessions ignore in-flight results', async () => {
  const store = createTripTaskStore();
  const scope = 'user/trip';
  let current = true;
  const request = { key: 'agent', kind: 'agent', tab: 'chat', isCurrent: () => current };
  await store.start(scope, {
    ...request, run: async () => { throw new TaskFailure(undefined, '@TravelSync please replan'); },
  });
  const notice = store.read(scope).notices[0];
  assert.equal(notice.draft, '@TravelSync please replan');
  assert.equal(notice.retry, undefined);
  const pending = store.start(scope, {
    ...request, run: async () => { current = false; return { tab: 'chat', id: 4 }; },
  });
  await pending;
  assert.equal(store.read(scope).notices.length, 0);
  assert.deepEqual(store.read(scope).unread, []);
});

test('each displayed notification expires after ten seconds and leaves unread results intact', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const store = createTripTaskStore();
  const scope = 'user/trip';
  const complete = id => store.start(scope, {
    key: 'recommendations', kind: 'recommendations', tab: 'places', isCurrent: () => true,
    run: async () => ({ tab: 'places', id }),
  });
  await complete(1);
  const [first] = store.read(scope).notices;
  store.startNoticeExpiry(scope, first.id);
  t.mock.timers.tick(4000);
  await complete(2);
  const [, second] = store.read(scope).notices;
  store.startNoticeExpiry(scope, first.id);
  store.startNoticeExpiry(scope, second.id);
  t.mock.timers.tick(5999);
  assert.deepEqual(store.read(scope).notices, [first, second]);
  t.mock.timers.tick(1);
  assert.deepEqual(store.read(scope).notices, [second]);
  t.mock.timers.tick(4000);
  assert.deepEqual(store.read(scope).notices, []);
  assert.deepEqual(store.read(scope).unread.map(result => result.id), [1, 2]);
});

test('manually closing a notification cancels its timer', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const store = createTripTaskStore();
  const scope = 'user/trip';
  await store.start(scope, {
    key: 'agent', kind: 'agent', tab: 'chat', isCurrent: () => true,
    run: async () => { throw new Error('Request failed'); },
  });
  const [notice] = store.read(scope).notices;
  store.startNoticeExpiry(scope, notice.id);
  store.dismiss(scope, notice.id);
  assert.deepEqual(store.read(scope).notices, []);
  const onChange = t.mock.fn();
  store.subscribe(onChange);
  t.mock.timers.tick(10000);
  assert.equal(onChange.mock.callCount(), 0);
});
