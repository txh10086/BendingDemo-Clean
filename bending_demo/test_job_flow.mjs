// 用页面实际加载的 job-view.js 模拟可控响应。不是求解结果。
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'web');
const sandbox = {window: {}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(root, 'job-view.js'), 'utf8'), sandbox);
const {decideArrival, exportsFor, acceptRerank, gapText} = sandbox.window.jobView;

function result(sha, id, solutions) {
  return {input_sha256: sha, solutions, id};
}

const sessionA = {revision: 1, activeJobId: 'A'};
const edited = decideArrival({revision: 2, activeJobId: 'A'}, {jobId: 'A', ticket: 1, result: result('sha-a', 'A', [{id: 'N01'}])});
assert.equal(edited.action, 'show');
assert.equal(edited.superseded, true);
assert.equal(edited.exportEnabled, false);
const blocked = exportsFor({superseded: true, ticket: 1, revision: 2, sha: 'sha-a', resultSha: 'sha-a', jobId: 'A', activeJobId: 'A', manual: '', manualCase: '', pipe: true});
for (const key of ['json', 'image', 'model', 'csv', 'zip']) assert.equal(blocked[key], false, key);

const startedB = {revision: 2, activeJobId: 'B'};
const lateA = decideArrival(startedB, {jobId: 'A', ticket: 1, result: result('sha-a', 'A', [{id: 'N01'}])});
assert.equal(lateA.action, 'ignore');
assert.equal(lateA.reason, 'late-or-replaced');
const currentB = decideArrival(startedB, {jobId: 'B', ticket: 2, result: result('sha-b', 'B', [{id: 'NB'}])});
assert.equal(currentB.action, 'show');
assert.equal(currentB.superseded, false);
assert.equal(currentB.exportEnabled, true);

const kept = decideArrival({revision: 3, activeJobId: 'C'}, {jobId: 'C', ticket: 3, result: result('sha-c', 'C', [{id: 'NC'}])});
assert.equal(kept.superseded, false);
assert.equal(kept.exportEnabled, true);
const keptFlags = exportsFor({superseded: false, ticket: 3, revision: 3, sha: 'sha-c', resultSha: 'sha-c', jobId: 'C', activeJobId: 'C', manual: '', manualCase: '', pipe: false});
assert.equal(keptFlags.zip, true);
assert.equal(keptFlags.csv, false);

assert.equal(acceptRerank(4, 4), true);
assert.equal(acceptRerank(4, 5), false);
assert.equal(gapText(null, 6), '待验证');
assert.equal(gapText(undefined, 6), '待验证');
assert.equal(gapText({min_clearance_mm: null}, 6), '未验证');
assert.equal(gapText({min_clearance_mm: 6.24}, 6), '6.24 / 要求 6.00');
assert.equal(gapText({min_clearance_mm: 6.24}, 6).includes('待验证'), false);
const partial = decideArrival({revision: 1, activeJobId: 'P'}, {jobId: 'P', ticket: 1, result: {input_sha256: 'sha-p', solutions: []}});
assert.equal(partial.action, 'show');
assert.equal(partial.exportEnabled, true);

console.log('job-view decisions: edit disables every export, late A cannot replace B, unchanged cancel stays exportable, unverified gap is 待验证');

const jobs = new Map();
let seq = 0;
let lastReleased = null;
const rerankPaths = [];
const planPosts = [];
const jobPosts = [];
let holdRerank = false;
const rerankWaiters = [];
const web = root;
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  const send = (code, body, type = 'application/json; charset=utf-8') => {
    const raw = Buffer.from(typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body));
    res.writeHead(code, {'Content-Type': type, 'Content-Length': raw.length});
    res.end(raw);
  };
  if (req.method === 'GET' && url.pathname === '/api/fixture-jobs') return send(200, [...jobs.values()].map(j => ({id: j.id, state: j.state, cancels: j.cancels, algorithm: j.algorithm})));
  if (req.method === 'GET' && url.pathname === '/api/fixture-counts') return send(200, {jobs: jobPosts.length, plans: planPosts.length, reranks: rerankPaths.length, held: rerankWaiters.length});
  if (req.method === 'POST' && url.pathname === '/api/fixture-hold-rerank') {
    let raw = '';
    req.on('data', c => { raw += c; });
    req.on('end', () => {
      const body = raw ? JSON.parse(raw) : {};
      holdRerank = body.hold !== false;
      send(200, {hold: holdRerank});
    });
    return;
  }
  if (req.method === 'POST' && url.pathname === '/api/fixture-release-rerank') {
    const finish = rerankWaiters.shift();
    if (finish) finish();
    return send(200, {released: !!finish});
  }
  if (req.method === 'POST' && url.pathname === '/api/fixture-release') {
    let raw = '';
    req.on('data', c => { raw += c; });
    req.on('end', () => {
      const body = JSON.parse(raw);
      const job = jobs.get(body.id);
      job.state = body.state;
      job.result = body.result;
      job.resultReady = true;
      lastReleased = body.result;
      send(200, {ok: true});
    });
    return;
  }
  if (req.method === 'POST' && url.pathname === '/api/network/jobs') {
    let raw = '';
    req.on('data', c => { raw += c; });
    req.on('end', () => {
      const body = JSON.parse(raw || '{}');
      const id = 'job' + (++seq);
      jobPosts.push(body.algorithm || '');
      jobs.set(id, {id, state: 'running', result: null, resultReady: false, cancels: 0, algorithm: body.algorithm || ''});
      send(202, {id, state: 'queued'});
    });
    return;
  }
  if (req.method === 'POST' && url.pathname === '/api/plan') {
    planPosts.push(url.pathname);
    return send(500, {error: 'fixture refused a new solve'});
  }
  const jobMatch = url.pathname.match(/^\/api\/network\/jobs\/(job\d+)(?:\/(status|result|preview|cancel))?$/);
  if (jobMatch && req.method === 'GET') {
    const job = jobs.get(jobMatch[1]);
    if (!job) return send(404, {error: 'missing'});
    if (jobMatch[2] === 'status' || !jobMatch[2]) {
      return send(200, {id: job.id, state: job.state, progress: {elapsed_ms: 10, valid_networks: job.result?.solutions?.length || 0}, result_available: !!job.resultReady, preview_version: 0, error: null});
    }
    if (jobMatch[2] === 'preview') return send(200, {preview: null, preview_version: 0});
    if (jobMatch[2] === 'result') return send(200, job.result);
  }
  if (jobMatch && req.method === 'POST' && jobMatch[2] === 'cancel') {
    const job = jobs.get(jobMatch[1]);
    if (job) job.cancels += 1;
    return send(200, {id: jobMatch[1], state: job?.state || 'cancelled'});
  }
  if (req.method === 'POST' && url.pathname.endsWith('/rerank')) {
    let raw = '';
    req.on('data', c => { raw += c; });
    req.on('end', () => {
      rerankPaths.push(url.pathname);
      const finish = () => {
        const late = holdRerank;
        if (url.pathname === '/api/plan/rerank') {
          const body = JSON.parse(raw || '{}');
          const ranked = structuredClone(body.result);
          ranked.candidates[0].developed_length_mm = late ? 11.1 : 77.7;
          ranked.candidates[0].id = late ? 'S-late' : 'S-ranked';
          return send(200, ranked);
        }
        const id = url.pathname.split('/')[4];
        const ranked = structuredClone(jobs.get(id)?.result || lastReleased);
        ranked.solutions.forEach((solution,i) => { solution.evaluation.score = late ? 1.25 : 9.4 + i/10; });
        ranked.solutions.forEach(solution => { solution.evaluation.profile = late ? 'shortest' : 'bends'; });
        send(200, ranked);
      };
      if (holdRerank) rerankWaiters.push(finish);
      else finish();
    });
    return;
  }
  if (url.pathname === '/api/health') return send(200, {version: 'fixture-not-solver', build_id: '__BUILD_ID__', restart_required: false, storage: {low_space: false}, active_jobs: 0});
  if (url.pathname === '/api/algorithms') {
    return send(200, [
      {id: 'templates', label: '仅模板枚举', available: true, network_only: false, description: '夹具', source: 'fixture', version: '0', source_url: ''},
      {id: 'astar', label: '有界 A*', available: true, network_only: false, description: '夹具', source: 'fixture', version: '0', source_url: ''},
      {id: 'eit_star', label: 'EIT*', available: true, network_only: false, description: '夹具', source: 'fixture', version: '0', source_url: ''},
      {id: 'network_baseline', label: '当前基线', available: true, network_only: true, description: '夹具', source: 'fixture', version: '0', source_url: '',
        defaults: {planner_options: {seed: 7, time_limit_s: 1.5, max_iterations: 24000, grid_step_mm: 20, attempts: 1}, network_options: {time_limit_s: 120, max_layouts: 128, beam_width: 2, layout_step_mm: 20, layout_strategy: 'feedback', joint_pose_search: true}, evaluation: {profile: 'balanced'}}, recommendations: {}}
    ]);
  }
  if (url.pathname === '/api/examples') return send(200, Array.from({length: 18}, (_, i) => ({name: 'FIXTURE ' + i, algorithm: 'templates', start: [0, 0, 0], end: [200, 80, 0], start_direction: [1, 0, 0], end_direction: [0, 1, 0], diameter_mm: 8, wall_mm: 1, radius_mm: 25, min_straight_mm: 20, clearance_mm: 6, obstacles: []})));
  if (url.pathname === '/api/network/examples') {
    return send(200, [{name: 'FIXTURE 三口', example_category: '厂家接头', algorithm: 'network_baseline', fitting_catalog: 'swagelok-316-rt/2.0', diameter_mm: 8, wall_mm: 1, radius_mm: 25, min_straight_mm: 20, clearance_mm: 6, ports: [{id: 'P1', group: 'G1', position: [0, 0, 0], axis: [0, 0, 1], connection_spec: 'tube-8'}, {id: 'P2', group: 'G1', position: [120, 0, 0], axis: [0, 0, 1], connection_spec: 'tube-8'}, {id: 'P3', group: 'G1', position: [240, 0, 0], axis: [1, 0, 0], connection_spec: 'tube-8'}]}]);
  }
  if (url.pathname === '/api/fittings') return send(200, {orientations: [[[1, 0, 0], [0, 1, 0], [0, 0, 1]]]});
  if (req.method === 'POST' && url.pathname === '/api/network/preview') {
    let raw = '';
    req.on('data', c => { raw += c; });
    req.on('end', () => {
      const task = JSON.parse(raw || '{}');
      send(200, {input: task, model: {parts: [], ports: task.ports || [], obstacles: []}});
    });
    return;
  }
  const rel = url.pathname === '/' ? 'index.html' : url.pathname.replace(/^\//, '');
  const file = path.resolve(web, rel);
  if (!file.startsWith(web) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(404, {error: 'missing'});
  const ext = path.extname(file);
  const types = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.woff2': 'font/woff2'};
  send(200, fs.readFileSync(file), types[ext] || 'application/octet-stream');
});

function solution(id, sha) {
  const metrics = {connection_length_mm: 100, length_mm: 80, fitting_length_mm: 20, bend_count: 1, fitting_count: 1, connection_count: 2, tube_count: 1, routing_fitting_count: 1, port_elbow_count: 0, large_c_count: 0, large_b_count: 0, large_c_excess_deg: 0, large_b_excess_deg: 0, total_c_deg: 90, max_c_deg: 90, max_b_deg: 0, total_b_deg: 0, sharp_bend_count: 0, min_corner_angle_deg: 90, sharp_bend_burden: 0, min_clearance_mm: 8, straight_margin_mm: 10, compactness_available: false, off_axis_length_mm: 0, non_orthogonal_bend_count: 0};
  return {input_sha256: sha, elapsed_ms: 12, solution_count: 1, solutions: [{id, pareto: false, metrics, evaluation: {profile: 'balanced', score: 1, weights: {length: 1, bends: 0, fittings: 0, connections: 0, large_c: 0, large_b: 0}, contributions: {length: 1, bends: 0, fittings: 0, connections: 0, large_c: 0, large_b: 0}, bend_cost_policy: 'legacy', fitting_count_policy: 'all_physical_fittings/2.0', angle_cost_policy: 'total_and_peak_c/2.0', compactness_policy: 'bounded_burden/2.0', compactness_weight: 0, regularity_weight: 0}, tubes: [{id: 'T1', group: 'G1', connection: ['P1', 'P2'], vertices: [[0, 0, 0], [10, 0, 0]], points: [[0, 0, 0], [10, 0, 0]], rows: [{step: 1, kind: 'TAIL', Y_mm: 10, B_deg: 0, C_deg: 0, R_mm: 0, bend_dir: ''}], roundtrip_position_error_mm: 0, metrics: {length_mm: 10, bend_count: 0, initial_b_deg: 0, large_c_count: 0, large_b_count: 0, straight_margin_mm: 10}, execution: {actual_algorithm: 'fixture'}}], fittings: [], bom: [], checks: {connectivity: 'PASS', circuit_isolation: 'PASS', port_occupancy: 'PASS', fitting_clearance: 'PASS', tube_collision: 'PASS', socket_straights: 'PASS', ybc_roundtrip: 'PASS'}, model: {parts: [], ports: []}}], termination: 'cancelled', failures: {}, unconnected_ports: [], partial: null, evaluation_reference: {length_mm: 100}, base_model: {parts: [], ports: []}, execution: {algorithm: 'network_baseline', layout_strategy: 'feedback', source_versions: {networkx: 'fixture'}, seed: 7, attempts: [], profile: {stages: {}, counters: {}}, first_complete_ms: 1}, input: {ports: [{id: 'P1', position: [0, 0, 0]}, {id: 'P2', position: [1, 0, 0]}, {id: 'P3', position: [2, 0, 0]}], groups: {G1: ['P1', 'P2', 'P3']}, radius_mm: 25, min_straight_mm: 20, clearance_mm: 6}};
}

await new Promise(resolve => server.listen(8791, '127.0.0.1', resolve));
const created = await fetch('http://127.0.0.1:9222/json/new?' + encodeURIComponent('http://127.0.0.1:8791/'), {method: 'PUT'});
if (!created.ok) {
  server.close();
  throw new Error('Chrome DevTools 不可用，函数级模拟已通过，浏览器路径未执行');
}
const target = await created.json();
const ws = new WebSocket(target.webSocketDebuggerUrl);
let rpc = 0;
const pending = new Map();
const pageErrors = [];
await new Promise(resolve => ws.addEventListener('open', resolve));
ws.addEventListener('message', event => {
  const msg = JSON.parse(event.data);
  if (msg.method === 'Runtime.exceptionThrown') pageErrors.push(msg.params?.exceptionDetails?.text || 'exception');
  if (msg.id && pending.has(msg.id)) pending.get(msg.id)(msg);
});
const send = (method, params = {}) => new Promise(resolve => { const id = ++rpc; pending.set(id, resolve); ws.send(JSON.stringify({id, method, params})); });
await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
await send('Page.navigate', {url: 'http://127.0.0.1:8791/'});
await new Promise(r => setTimeout(r, 1800));
const evalJson = async expression => {
  const msg = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
  if (msg.result?.exceptionDetails || msg.exceptionDetails) throw new Error(JSON.stringify(msg.result?.exceptionDetails || msg.exceptionDetails));
  return msg.result.result.value;
};
await evalJson(`document.getElementById('mode-network').click()`);
await new Promise(r => setTimeout(r, 700));
await evalJson(`document.getElementById('generate').click()`);
const waitJob = async n => {
  for (let i = 0; i < 30; i++) {
    const list = await (await fetch('http://127.0.0.1:8791/api/fixture-jobs')).json();
    if (list.length >= n) return list;
    await new Promise(r => setTimeout(r, 150));
  }
  throw new Error('job was not created');
};
let list = await waitJob(1);
const release = (id, state, body) => fetch('http://127.0.0.1:8791/api/fixture-release', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id, state, result: body})});
await evalJson(`{const input=document.querySelector('#net-ports input'); input.value='15'; input.dispatchEvent(new Event('input',{bubbles:true})); 'edited'}`);
await release(list[0].id, 'cancelled', solution('NA', 'sha-a'));
await new Promise(r => setTimeout(r, 800));
const afterA = await evalJson(`(() => ({message: document.getElementById('message').textContent, zip: document.getElementById('net-zip').disabled, json: document.getElementById('json').disabled, image: document.getElementById('image').disabled, model: document.getElementById('net-model').disabled, csv: document.getElementById('csv').disabled, label: document.getElementById('net-zip').textContent}))()`);
// Editing a running job invalidates the owner immediately. Its late
// result must not be displayed or bind an exportable solution.
const invalidated = await evalJson("({lifecycle:window.workbenchState.value.lifecycle, reason:window.workbenchState.value.reason, oldVisible:[...document.querySelectorAll('#candidates button')].some(b=>b.textContent.includes('NA'))})");
assert.equal(invalidated.lifecycle, 'idle', JSON.stringify(invalidated));
assert.match(invalidated.reason, /修改/);
assert.equal(invalidated.oldVisible, false);
assert.ok(jobs.get(list[0].id).cancels > 0, 'edited job did not request cancellation');
assert.equal(afterA.zip && afterA.json && afterA.image && afterA.model && afterA.csv, true, JSON.stringify(afterA));
await evalJson(`document.getElementById('generate').click()`);
list = await waitJob(2);
const success = solution('NB', 'sha-b');
success.termination = 'finished';
await release(list[1].id, 'completed', success);
await new Promise(r => setTimeout(r, 800));
const afterB = await evalJson(`(() => ({message: document.getElementById('message').textContent, zip: document.getElementById('net-zip').disabled, label: document.getElementById('net-zip').textContent, candidate: document.querySelector('#candidates button')?.textContent || ''}))()`);
assert.equal(afterB.zip, false, JSON.stringify(afterB));
assert.equal(afterB.label, '导出整网 ZIP');
assert.equal(afterB.candidate.includes('NB'), true, JSON.stringify(afterB));
assert.equal(afterB.message.includes('修改输入之前'), false);
const late = await evalJson(`window.jobView.decideArrival({revision: 9, activeJobId: 'B'}, {jobId: 'A', ticket: 1, result: {input_sha256: 'sha-a', solutions: [{id: 'NA'}]}})`);
assert.equal(late.action, 'ignore');
assert.equal((await evalJson(`document.querySelector('#candidates button').textContent`)).includes('NB'), true);

const counts = async () => (await fetch('http://127.0.0.1:8791/api/fixture-counts')).json();
const beforeCompare = await counts();
await evalJson(`document.getElementById('compare').click()`);
list = await waitJob(beforeCompare.jobs + 1);
const firstJob = list[beforeCompare.jobs];
const firstBody = solution(firstJob.algorithm + '-1', 'sha-cmp');
const alternate = structuredClone(firstBody.solutions[0]);
alternate.id = firstJob.algorithm + '-2';
alternate.metrics = {...alternate.metrics, connection_length_mm: 140, bend_count: 3};
firstBody.solutions.push(alternate);
firstBody.solution_count = 2;
firstBody.termination = 'finished';
firstBody.elapsed_ms = 1500;
await release(firstJob.id, 'completed', firstBody);
list = await waitJob(beforeCompare.jobs + 2);
const secondJob = list[beforeCompare.jobs + 1];
const secondBody = solution(secondJob.algorithm + '-1', 'sha-cmp');
secondBody.termination = 'finished';
secondBody.elapsed_ms = 2100;
await release(secondJob.id, 'completed', secondBody);
await new Promise(r => setTimeout(r, 900));
const compared = await evalJson(`(() => ({rows: document.getElementById('compare-rows').textContent, progress: document.getElementById('compare-progress').textContent, message: document.getElementById('message').textContent, buttons: document.querySelectorAll('#compare-rows button').length}))()`);
assert.equal(compared.rows.includes(firstJob.algorithm), true, JSON.stringify(compared));
assert.equal(compared.rows.includes(secondJob.algorithm), true, JSON.stringify(compared));
assert.equal(compared.rows.includes('完整通过'), true, JSON.stringify(compared));
assert.equal(compared.progress.includes('保存 2 项'), true, JSON.stringify(compared));
assert.equal(compared.buttons, 2, JSON.stringify(compared));
assert.equal(compared.message.includes('undefined'), false, JSON.stringify(compared));
assert.equal(pageErrors.some(item => item.includes('solutions') || item.includes("reading '0'")), false, JSON.stringify(pageErrors));
const afterCompare = await counts();
assert.equal(afterCompare.jobs - beforeCompare.jobs, 2);
assert.deepEqual(jobPosts.slice(-2), [firstJob.algorithm, secondJob.algorithm]);
const rowDump = await evalJson(`(() => ({wanted: ${JSON.stringify(firstJob.algorithm)}, rows: [...document.querySelectorAll('#compare-rows tr')].map(row => row.textContent)}))()`);
assert.equal(rowDump.rows.some(row => row.includes(firstJob.algorithm)), true, JSON.stringify(rowDump));
await evalJson(`([...document.querySelectorAll('#compare-rows tr')].find(row => row.textContent.includes(${JSON.stringify(firstJob.algorithm)})).querySelector('button').click(), 'view')`);
await new Promise(r => setTimeout(r, 200));
const viewed = await evalJson(`(() => ({candidate: document.querySelector('#candidates button')?.textContent || '', job: window.networkWorkbench.editContext().job_id, solution: window.networkWorkbench.editContext().solution_id, zip: document.getElementById('net-zip').disabled}))()`);
assert.equal(viewed.job, firstJob.id, JSON.stringify(viewed));
assert.equal(viewed.solution, firstJob.algorithm + '-1', JSON.stringify(viewed));
assert.equal(viewed.zip, false, JSON.stringify(viewed));
await evalJson(`([...document.querySelectorAll('#candidates button')].find(button => button.textContent.includes(${JSON.stringify(firstJob.algorithm + '-2')})).click(), 'switch')`);
const switched = await evalJson(`(() => ({job: window.networkWorkbench.editContext().job_id, solution: window.networkWorkbench.editContext().solution_id, zip: document.getElementById('net-zip').disabled}))()`);
assert.equal(switched.job, firstJob.id, JSON.stringify(switched));
assert.equal(switched.solution, firstJob.algorithm + '-2', JSON.stringify(switched));
assert.equal(switched.zip, false, JSON.stringify(switched));

const beforeEval = await counts();
const evalHost = await evalJson(`(() => { const input = document.getElementById('weight-length'); const host = input.closest('#evaluation-controls'); input.value = '40'; input.dispatchEvent(new Event('input', {bubbles: true})); input.dispatchEvent(new Event('change', {bubbles: true})); document.getElementById('eval-rerank').click(); return !!host; })()`);
assert.equal(evalHost, true);
let ranked;
for (let i = 0; i < 30; i++) {
  ranked = await evalJson(`(() => ({reason: document.getElementById('net-reason').textContent, message: document.getElementById('message').textContent, zip: document.getElementById('net-zip').disabled, job: window.networkWorkbench.editContext().job_id, solution: window.networkWorkbench.editContext().solution_id, note: document.getElementById('eval-note').textContent}))()`);
  if (ranked.reason.includes('9.5000')) break;
  await new Promise(r => setTimeout(r, 100));
}
const afterEval = await counts();
assert.equal(afterEval.jobs, beforeEval.jobs, JSON.stringify(afterEval));
assert.equal(afterEval.plans, beforeEval.plans);
assert.equal(afterEval.reranks, beforeEval.reranks + 1, JSON.stringify(rerankPaths));
assert.equal(ranked.reason.includes('少弯'), true, JSON.stringify(ranked));
assert.equal(ranked.reason.includes('9.5000'), true, JSON.stringify(ranked));
assert.equal(ranked.message.includes('参数已修改'), false, JSON.stringify(ranked));
assert.equal(ranked.zip, false, JSON.stringify(ranked));
assert.equal(ranked.job, firstJob.id, JSON.stringify(ranked));
assert.equal(ranked.solution, switched.solution, JSON.stringify(ranked));
await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST'});
await evalJson(`(() => { const input = document.getElementById('weight-bends'); input.value = '80'; input.dispatchEvent(new Event('input', {bubbles: true})); input.dispatchEvent(new Event('change', {bubbles: true})); document.getElementById('eval-rerank').click(); return 'again'; })()`);
for (let i = 0; i < 20 && rerankWaiters.length === 0; i++) await new Promise(r => setTimeout(r, 100));
assert.equal(rerankWaiters.length, 1);
await evalJson(`(() => { const input = document.getElementById('diameter'); input.value = '10'; input.dispatchEvent(new Event('input', {bubbles: true})); return 'geometry'; })()`);
await fetch('http://127.0.0.1:8791/api/fixture-release-rerank', {method: 'POST'});
let afterGeometry;
for (let i = 0; i < 8; i++) {
  afterGeometry = await evalJson(`(() => ({message: document.getElementById('message').textContent, zip: document.getElementById('net-zip').disabled, json: document.getElementById('json').disabled, reason: document.getElementById('net-reason').textContent}))()`);
  if (afterGeometry.reason.includes('1.2500') || afterGeometry.zip === false) break;
  await new Promise(r => setTimeout(r, 100));
}
const afterLate = await counts();
assert.equal(afterGeometry.message.includes('表单已改'), true, JSON.stringify(afterGeometry));
assert.equal(afterGeometry.zip && afterGeometry.json, true, JSON.stringify(afterGeometry));
assert.equal(afterGeometry.reason.includes('1.2500'), false, JSON.stringify(afterGeometry));
assert.equal(afterLate.jobs, beforeEval.jobs);
assert.equal(afterLate.plans, beforeEval.plans);

await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hold: false})});
await evalJson(`document.getElementById('mode-single').click()`);
await new Promise(r => setTimeout(r, 400));
const single = {
  execution: {actual_algorithm: 'templates', source: {source: 'fixture', version: '0'}, options: {seed: 7}, attempts: [{backend: 'local.templates', checked_candidates: 1}]},
  valid_candidate_count: 1, candidate_count: 1, elapsed_ms: 10, rejections: {},
  input: {start: [0, 0, 0], end: [80, 0, 0], obstacles: [], clearance_mm: 6},
  candidate_archive: [{id: 'S1', score: 2, bend_count: 1, developed_length_mm: 80, method: 'fixture', points: [[0, 0, 0], [80, 0, 0]], vertices: [[0, 0, 0], [80, 0, 0]], rows: [], metrics: {min_clearance_mm: 8}, roundtrip_position_error_mm: 0, checks: {endpoint_tangents: 'PASS', radius_and_straight: 'PASS', finished_tube_obstacles: 'PASS', self_interference: 'PASS', axis_ranges: 'PASS', ybc_roundtrip: 'PASS'}}],
  candidates: [{id: 'S1', score: 2, bend_count: 1, developed_length_mm: 80, method: 'fixture', points: [[0, 0, 0], [80, 0, 0]], vertices: [[0, 0, 0], [80, 0, 0]], rows: [], metrics: {min_clearance_mm: 8}, roundtrip_position_error_mm: 0, checks: {endpoint_tangents: 'PASS', radius_and_straight: 'PASS', finished_tube_obstacles: 'PASS', self_interference: 'PASS', axis_ranges: 'PASS', ybc_roundtrip: 'PASS'}}]
};
await evalJson(`document.getElementById('single-evaluation').checked = true; window.bendingPage.showResult(${JSON.stringify(single)}); 'shown'`);
const beforeSingle = await counts();
await evalJson(`(() => { const input = document.getElementById('weight-length'); input.value = '55'; input.dispatchEvent(new Event('input', {bubbles: true})); input.dispatchEvent(new Event('change', {bubbles: true})); document.getElementById('eval-rerank').click(); return 'single-eval'; })()`);
let afterSingle;
for (let i = 0; i < 30; i++) {
  afterSingle = await evalJson(`(() => ({candidate: document.querySelector('#candidates button')?.textContent || '', stale: window.bendingPage.stale, note: document.getElementById('eval-note').textContent, status: document.getElementById('status').textContent}))()`);
  if (afterSingle.candidate.includes('S-ranked')) break;
  await new Promise(r => setTimeout(r, 100));
}
const singleCounts = await counts();
assert.equal(singleCounts.plans, beforeSingle.plans, JSON.stringify(singleCounts));
assert.equal(singleCounts.jobs, beforeSingle.jobs);
assert.equal(rerankPaths.at(-1), '/api/plan/rerank');
assert.equal(afterSingle.candidate.includes('S-ranked'), true, JSON.stringify(afterSingle));
assert.equal(afterSingle.candidate.includes('77.7'), true, JSON.stringify(afterSingle));
assert.equal(afterSingle.stale, false, JSON.stringify(afterSingle));
assert.equal(afterSingle.note.includes('服务器评分'), true, JSON.stringify(afterSingle));
await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hold: true})});
await evalJson(`(() => { const input = document.getElementById('weight-bends'); input.value = '15'; input.dispatchEvent(new Event('input', {bubbles: true})); input.dispatchEvent(new Event('change', {bubbles: true})); document.getElementById('eval-rerank').click(); return 'late-single'; })()`);
for (let i = 0; i < 20 && rerankWaiters.length === 0; i++) await new Promise(r => setTimeout(r, 100));
assert.equal(rerankWaiters.length, 1);
await evalJson(`(() => { const input = document.getElementById('sx'); input.value = '12'; input.dispatchEvent(new Event('input', {bubbles: true})); return 'geometry'; })()`);
await fetch('http://127.0.0.1:8791/api/fixture-release-rerank', {method: 'POST'});
let lateSingle;
for (let i = 0; i < 8; i++) {
  lateSingle = await evalJson(`(() => ({candidate: document.querySelector('#candidates button')?.textContent || '', stale: window.bendingPage.stale, status: document.getElementById('status').textContent, json: document.getElementById('json').disabled}))()`);
  if (lateSingle.candidate.includes('S-late') || lateSingle.stale === false) break;
  await new Promise(r => setTimeout(r, 100));
}
assert.equal(lateSingle.candidate.includes('S-late'), false, JSON.stringify(lateSingle));
assert.equal(lateSingle.stale, true, JSON.stringify(lateSingle));
assert.equal(lateSingle.status.includes('参数已修改'), true, JSON.stringify(lateSingle));
assert.equal(lateSingle.json, true, JSON.stringify(lateSingle));
await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hold: false})});
const modeCandidate = structuredClone(single);
modeCandidate.candidates[0].id = 'C01';
modeCandidate.candidate_archive[0].id = 'C01';
await evalJson(`document.getElementById('single-evaluation').checked = true; window.bendingPage.showResult(${JSON.stringify(modeCandidate)}); 'shown'`);
await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hold: true})});
await evalJson(`(() => { const input = document.getElementById('weight-length'); input.value = '33'; input.dispatchEvent(new Event('input', {bubbles: true})); input.dispatchEvent(new Event('change', {bubbles: true})); document.getElementById('eval-rerank').click(); return 'held'; })()`);
for (let i = 0; i < 20 && rerankWaiters.length === 0; i++) await new Promise(r => setTimeout(r, 100));
assert.equal(rerankWaiters.length, 1);
await evalJson(`document.getElementById('mode-network').click()`);
await new Promise(r => setTimeout(r, 300));
await fetch('http://127.0.0.1:8791/api/fixture-release-rerank', {method: 'POST'});
let afterMode;
for (let i = 0; i < 8; i++) {
  afterMode = await evalJson(`(() => ({status: document.getElementById('status').textContent, json: document.getElementById('json').disabled, candidate: document.querySelector('#candidates button')?.textContent || '', network: document.body.classList.contains('network-mode')}))()`);
  if (afterMode.status.includes('几何检查通过') || afterMode.candidate.includes('C01') || afterMode.candidate.includes('S-late') || afterMode.json === false) break;
  await new Promise(r => setTimeout(r, 100));
}
assert.equal(afterMode.network, true, JSON.stringify(afterMode));
assert.equal(afterMode.status.includes('网络参数待生成'), true, JSON.stringify(afterMode));
assert.equal(afterMode.status.includes('几何检查通过'), false, JSON.stringify(afterMode));
assert.equal(afterMode.candidate.includes('C01') || afterMode.candidate.includes('S-late'), false, JSON.stringify(afterMode));
assert.equal(afterMode.json, true, JSON.stringify(afterMode));
const beforeImport = await counts();
await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hold: false})});
await evalJson(`document.getElementById('generate').click()`);
list = await waitJob(beforeImport.jobs + 1);
const taskAJob = list[beforeImport.jobs];
const taskA = solution('N01', 'sha-task-a');
taskA.termination = 'finished';
taskA.input.ports[0].id = 'S';
taskA.input.ports[0].position = [-200, 0, 0];
await release(taskAJob.id, 'completed', taskA);
let shownA;
for (let i = 0; i < 20; i++) {
  shownA = await evalJson(`(() => ({status: document.getElementById('status').textContent, candidate: document.querySelector('#candidates button')?.textContent || ''}))()`);
  if (shownA.candidate.includes('N01') && shownA.status.includes('整网几何检查通过')) break;
  await new Promise(r => setTimeout(r, 100));
}
assert.equal(shownA.candidate.includes('N01'), true, JSON.stringify(shownA));
await fetch('http://127.0.0.1:8791/api/fixture-hold-rerank', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({hold: true})});
await evalJson(`(() => { const input = document.getElementById('weight-length'); input.value = '44'; input.dispatchEvent(new Event('input', {bubbles: true})); input.dispatchEvent(new Event('change', {bubbles: true})); document.getElementById('eval-rerank').click(); return 'held-network'; })()`);
for (let i = 0; i < 20 && rerankWaiters.length === 0; i++) await new Promise(r => setTimeout(r, 100));
assert.equal(rerankWaiters.length, 1);
const taskB = {name: 'TASK-B', algorithm: 'network_baseline', diameter_mm: 8, wall_mm: 1, radius_mm: 25, min_straight_mm: 20, clearance_mm: 6, ports: [{id: 'S', group: 'G1', position: [-240, 0, 0], axis: [0, 0, 1]}, {id: 'P2', group: 'G1', position: [120, 0, 0], axis: [0, 0, 1]}, {id: 'P3', group: 'G1', position: [240, 0, 0], axis: [1, 0, 0]}]};
await evalJson(`window.networkWorkbench.load(${JSON.stringify(taskB)})`);
await fetch('http://127.0.0.1:8791/api/fixture-release-rerank', {method: 'POST'});
let afterImport;
for (let i = 0; i < 8; i++) {
  afterImport = await evalJson(`(() => ({status: document.getElementById('status').textContent, message: document.getElementById('message').textContent, candidate: document.querySelector('#candidates button')?.textContent || '', json: document.getElementById('json').disabled, zip: document.getElementById('net-zip').disabled, x: document.querySelector('#net-ports [data-field="position"][data-index="0"]').value, edit: document.getElementById('main-fitting-start').disabled, ready: window.networkWorkbench.editContext().ready}))()`);
  if (afterImport.candidate.includes('N01') || afterImport.status.includes('整网几何检查通过') || afterImport.ready || afterImport.edit === false) break;
  await new Promise(r => setTimeout(r, 100));
}
assert.equal(afterImport.x, '-240', JSON.stringify(afterImport));
assert.equal(afterImport.status.includes('网络参数待生成'), true, JSON.stringify(afterImport));
assert.equal(afterImport.status.includes('整网几何检查通过'), false, JSON.stringify(afterImport));
assert.equal(afterImport.candidate.includes('N01'), false, JSON.stringify(afterImport));
assert.equal(afterImport.ready, false, JSON.stringify(afterImport));
assert.equal(afterImport.edit, true, JSON.stringify(afterImport));
assert.equal(afterImport.json && afterImport.zip, true, JSON.stringify(afterImport));
const {comparisonRecord, inputShouldInvalidate} = sandbox.window.jobView;
const wrapped = {result: {solutions: [{id: 'N01', metrics: {bend_count: 2}}], elapsed_ms: 1200, termination: 'finished'}, ticket: 4, jobId: 'job9', superseded: false};
const record = comparisonRecord(wrapped, '');
assert.equal(record.solution.id, 'N01');
assert.equal(record.result.elapsed_ms, 1200);
assert.equal(comparisonRecord(null, '').result, null);
assert.equal(inputShouldInvalidate({id: 'weight-length', closest: sel => sel === '#evaluation-controls'}), false);
assert.equal(inputShouldInvalidate({id: 'diameter', closest: () => null}), true);
ws.close();
server.close();
console.log('browser fixture (not a native solver): compare saved two results, evaluation reranked without a new solve, late rerank did not restore exports');
