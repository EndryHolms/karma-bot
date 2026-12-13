import { test } from 'node:test';
import assert from 'node:assert/strict';
import { healthy, recover, cooldown } from '../.github/karma-watchdog.mjs';

const pause = async () => {};
const up = 'Bot is alive';
const active = { name: 'karma-bot-us', suspended: 'not_suspended' };
function mock(t, ...responses) {
  return t.mock.method(globalThis, 'fetch', async () => {
    const next = responses.shift();
    if (typeof next === 'number') return new Response(null, {status: next});
    if (typeof next === 'string') return new Response(next);
    if (!next) throw Error('Unexpected request');
    return Response.json(next);
  });
}
process.env.RENDER_API_KEY = process.env.GH_TOKEN = 'test';

test('transient errors do not trigger restart', async t => {
  mock(t, 503, 503, up);
  assert.equal(await healthy(pause), true);
});
test('persistent 503: exactly one POST and recovery check', async t => {
  const f = mock(t, 503, 503, 503, active, 503, 200, 503, up);
  assert.equal(await healthy(pause), false);
  await recover(pause);
  const posts = f.mock.calls.filter(c => c.arguments[1].method === 'POST');
  assert.equal(posts.length, 1);
  assert.match(posts[0].arguments[0], /\/restart$/);
});
test('do not touch paused service', async t => {
  mock(t, {...active, suspended: 'suspended'});
  await assert.rejects(recover(pause), /suspended/);
});
test('recheck before POST', async t => {
  const f = mock(t, active, up);
  await recover(pause);
  assert.equal(f.mock.callCount(), 2);
});
test('unexpected HTTP response stops recovery', async t => {
  mock(t, 403);
  await assert.rejects(healthy(pause), /Unexpected health/);
});
test('cooldown counts failed attempts but not skipped steps', async t => {
  const runs = {total_count: 1, workflow_runs: [{id: 1}]};
  const jobs = conclusion => ({total_count: 1, jobs: [{steps: [{
    name: 'Restart Karma', completed_at: new Date().toISOString(), conclusion
  }]}]});
  mock(t, runs, jobs('skipped'), runs, jobs('failure'), runs, 403);
  await cooldown();
  await assert.rejects(cooldown(), /cooldown/);
  await assert.rejects(cooldown(), /403/);
});
