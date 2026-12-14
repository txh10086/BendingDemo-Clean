/* 任务结果是否还能代表当前输入。页面与测试共用，不保存几何。 */
(function () {
  function decideArrival(session, arrival) {
    if (!arrival || arrival.jobId !== session.activeJobId) {
      return {action: 'ignore', reason: 'late-or-replaced'};
    }
    const superseded = arrival.ticket !== session.revision;
    const sha = arrival.result && arrival.result.input_sha256 || '';
    return {action: 'show', superseded: superseded, sha: sha,
      exportEnabled: !superseded && !!sha};
  }

  function exportsFor(bind) {
    const current = !!(bind && !bind.superseded && bind.ticket === bind.revision
      && bind.resultSha && bind.resultSha === bind.sha
      && (bind.jobId === bind.activeJobId || (bind.manual && bind.manual === bind.manualCase)));
    return {json: current, image: current, model: current, csv: current && !!bind.pipe, zip: current};
  }

  function acceptRerank(sentTicket, currentTicket) {
    return sentTicket === currentTicket;
  }

  function comparisonRecord(outcome, error) {
    const result = outcome && outcome.result || null;
    const solution = result && Array.isArray(result.solutions) ? result.solutions[0] || null : null;
    return {result: result, jobId: outcome ? outcome.jobId : null, ticket: outcome ? outcome.ticket : null,
      superseded: !!(outcome && outcome.superseded), solution: solution, error: error || ''};
  }

  function inputShouldInvalidate(target) {
    const id = target && target.id || '';
    if (id.startsWith('net-lock-') && id !== 'net-locks') return false;
    if (target && target.closest && target.closest('#evaluation-controls')) return false;
    return true;
  }

  function gapText(metrics, required) {
    if (!metrics) return '待验证';
    if (metrics.min_clearance_mm == null) return '未验证';
    const requirement = required == null ? '未验证' : Number(required).toFixed(2);
    return Number(metrics.min_clearance_mm).toFixed(2) + ' / 要求 ' + requirement;
  }

  window.jobView = {decideArrival: decideArrival, exportsFor: exportsFor, acceptRerank: acceptRerank, gapText: gapText,
    comparisonRecord: comparisonRecord, inputShouldInvalidate: inputShouldInvalidate};
})();
