// Run actual workbench handler text against a controlled DOM and clock.
// This is not a full browser or user-interaction benchmark.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '../src/gobshite/data/saa_annotator.html'), 'utf8');
const handlers = ['function effortDisplay', 'function effortPause', "$('download').onclick"].map(prefix => {
    const line = html.split('\n').find(x => x.startsWith(prefix));
    assert.ok(line, 'Missing workbench handler: ' + prefix);
    return line;
});

function fixture() {
    const elements = {};
    const ctx = vm.createContext({
        data: {measure_effort: true}, effort: new Map(), tasks: [{id: 'x', family: 'goat'}],
        index: 0, key: t => t.id + '|' + t.family, decisions: new Map(),
        started: null, timingKey: null, dirty: false, now: 0, review: {},
        performance: {now: () => ctx.now}, $: id => elements[id] ??= {},
        document: {createElement: () => ({click() {}})},
        URL: {createObjectURL: () => 'blob:test', revokeObjectURL() {}},
        Blob, setTimeout: () => {}, status: () => {}
    });
    vm.runInContext(handlers.join('\n'), ctx);
    return {ctx, elements};
}

test('untimed hint is not reported as a zero-duration measurement', () => {
    const {ctx, elements} = fixture();
    ctx.effort.set('x|goat', {elapsed_ms: 0, starts: 0, hint_uses: 1});
    ctx.effortDisplay();
    assert.equal(elements.effortTime.textContent, 'Not timed');
});

test('ordinary export pauses running stopwatch and preserves elapsed milliseconds', () => {
    const {ctx, elements} = fixture();
    ctx.effort.set('x|goat', {elapsed_ms: 125, starts: 1, hint_uses: 0});
    ctx.started = 100;
    ctx.timingKey = 'x|goat';
    ctx.now = 1100;
    elements.download.onclick();
    assert.equal(ctx.started, null);
    assert.equal(ctx.effort.get('x|goat').elapsed_ms, 1125);
    ctx.now = 5000;
    ctx.effortPause();
    assert.equal(ctx.effort.get('x|goat').elapsed_ms, 1125);
    assert.equal(ctx.dirty, true);
});

test('genuinely timed zero remains distinguishable from missing', () => {
    const {ctx, elements} = fixture();
    ctx.effort.set('x|goat', {elapsed_ms: 0, starts: 1, hint_uses: 0});
    ctx.effortDisplay();
    assert.equal(elements.effortTime.textContent, '0.0 s · paused');
});

test('ordinary untimed export is still available', () => {
    const {ctx, elements} = fixture();
    ctx.data.measure_effort = false;
    ctx.dirty = true;
    elements.download.onclick();
    assert.equal(ctx.dirty, false);
    assert.deepEqual(Array.from(ctx.review.decisions), []);
});
