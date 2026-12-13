import { appendFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

const health = 'https://karma-bot-us.onrender.com/';
const service = 'https://api.render.com/v1/services/srv-d9igturtqb8s738spaa0';
const actions = 'https://api.github.com/repos/EndryHolms/karma-bot/actions';
const hour = 3600000;

export async function probe() {
  let response;
  try {
    response = await fetch(health, { redirect: 'manual', signal: AbortSignal.timeout(90000) });
  } catch (error) {
    if (error.name !== 'TimeoutError') throw error; // Don't restart on runner DNS/TLS failures.
    console.log('Health check timed out');
    return false;
  }
  console.log('Health HTTP', response.status);
  if (response.status >= 500) return false;
  if (response.status !== 200 || (await response.text()).trim() !== 'Bot is alive') {
    throw new Error('Unexpected health response; manual investigation required');
  }
  return true;
}

async function api(url, token, method = 'GET') {
  if (!token) throw new Error('Missing API credential');
  const res = await fetch(url, {
    method, redirect: 'error', signal: AbortSignal.timeout(20000),
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/json' },
  });
  if (!res.ok) throw new Error(method + ' ' + new URL(url).hostname + ' HTTP ' + res.status);
  if (method === 'GET') return res.json();
}

// Use step history as a persistent latch, even if a POST timed out after reaching Render.
export async function cooldown(now = Date.now()) {
  const get = path => api(actions + path, process.env.GH_TOKEN);
  const since = encodeURIComponent('>=' + new Date(now - 7 * hour).toISOString());
  const runs = await get('/workflows/karma-watchdog.yml/runs?per_page=100&created=' + since);
  if (runs.total_count !== runs.workflow_runs.length) throw new Error('Incomplete run history');
  for (const run of runs.workflow_runs) {
    if (String(run.id) === process.env.GITHUB_RUN_ID) continue;
    const jobs = await get('/runs/' + run.id + '/jobs?filter=all&per_page=100');
    if (jobs.total_count !== jobs.jobs.length) throw new Error('Incomplete job history');
    for (const job of jobs.jobs) {
      for (const step of job.steps) {
        if (step.name !== 'Restart Karma' || step.conclusion === 'skipped') continue;
        const end = Date.parse(step.completed_at);
        if (!Number.isFinite(end) || now - end < 6 * hour) throw new Error('Restart cooldown active');
      }
    }
  }
}

export async function healthy(pause = sleep) {
  for (let attempt = 0; attempt < 3; attempt++) {
    if (attempt) await pause(60000);
    if (await probe()) return true;
  }
  return false;
}

export async function recover(pause = sleep) {
  const key = process.env.RENDER_API_KEY;
  const data = await api(service, key);
  if (data.name !== 'karma-bot-us' || data.suspended !== 'not_suspended') {
    throw new Error('Wrong service or suspended by operator');
  }
  if (await probe()) return;
  await api(service + '/restart', key, 'POST');
  console.log('Restart accepted; waiting for recovery');
  await pause(60000);
  if (!(await healthy(pause))) throw new Error('Karma still unavailable after restart');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv[2] === 'check' && !(await healthy())) {
    await cooldown();
    appendFileSync(process.env.GITHUB_OUTPUT, 'restart=yes\n');
  } else if (process.argv[2] === 'restart') {
    await recover();
  }
}
