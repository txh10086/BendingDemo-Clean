// Run with Node.js, or import and await the exported function in node_repl.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

module.exports = async function testManualBoxWorkflow() {
    const elements = new Map(), draws = [], requests = [], downloads = [], queued = [];
    const context2d = {
        clearRect() {}, drawImage() {}, setLineDash() {}, fillText() {},
        strokeRect(...args) { draws.push({color: this.strokeStyle, args}); }
    };
    function element(id) {
        if (!elements.has(id)) elements.set(id, {
            value: '', checked: false, disabled: false, textContent: '', innerHTML: '', style: {},
            classList: {toggle() {}}, replaceChildren() {}, appendChild() {},
            getContext: () => context2d,
            getBoundingClientRect: () => ({left: 50, top: 100, width: 400, height: 200}),
            setPointerCapture() {}, hasPointerCapture: () => true, releasePointerCapture() {}
        });
        return elements.get(id);
    }
    let removeButtons = [];
    const externalData = {parts: [{name: 'old-result'}], frame: 'camera_00000', halcon: 'test'};
    const sandbox = vm.createContext({
        window: {addEventListener() {}},
        document: {
            getElementById: element,
            querySelectorAll: selector => selector === '[data-remove-box]' ? removeButtons : [],
            body: {appendChild() {}},
            createElement: () => ({click() { downloads.push(this.download); }, remove() {}})
        },
        DATA: externalData,
        applyRegistrationResults(data) { Object.assign(externalData, data); },
        schedule() {}, queueMicrotask(fn) { queued.push(fn); }, setTimeout(fn) { fn(); },
        URL: {createObjectURL: () => 'blob:test', revokeObjectURL() {}},
        Blob: require('node:buffer').Blob,
        btoa: str => Buffer.from(str, 'binary').toString('base64'),
        fetch: async (url, options) => {
            const body = JSON.parse(options.body);
            requests.push({url, body});
            return {ok: true, json: async () => ({
                crops: body.detections.map((detection, i) => ({
                    ply: `${i+1}_${detection.class_name}.ply`, detection, point_count: 30
                })), projected_in_image: 100, total_points: 100, mapping_mode: 'xy'
            })};
        }
    });
    let source = fs.readFileSync(path.join(__dirname, 'workflow.js'), 'utf8');
    const end = source.lastIndexOf('})();');
    source = source.slice(0, end) + `globalThis.api={WF,REG,manualBox,bindManualBoxEditor,
        addManualBox,activeBoxData,prepareDetectionImage,buildDetection,buildCrop,
        drawBoxes,currentCropKey,runAutomaticCrop,readyCrops,bindWorkflow,
        cropInput,loadCropSourceDirectory,selectCropSource,loadManualCropMapping,
        deleteDetectionBox,undoDeletedBox,boxAtPoint,
        setOldResults(){cropResultKey=currentCropKey();REG.resultKey=registrationKey();REG.zip='old';},
        getCropKey:()=>cropResultKey};` + source.slice(end);
    new vm.Script(source).runInContext(sandbox);
    const a = sandbox.api;
    const file = name => ({name, size: 10, lastModified: 1, arrayBuffer: async () => new ArrayBuffer(4)});
    Object.assign(a.WF, {
        stage: 'detection', detFile: file('scene.png'),
        detImg: {complete: true, naturalWidth: 1600, naturalHeight: 800},
        modelInfo: {classes: {0: 'A', 1: 'B'}},
        livePrediction: {images: [{image_path: 'scene.png', width: 1600, height: 800,
            detections: [{class_id: 0, class_name: 'A', confidence: .7, xyxy: [100, 100, 200, 200]}]}]},
        sourcePly: file('fused_cloud.ply'), mappingReport: {preview: {width: 1600, height: 800}},
        backend: {device: 'test', capabilities: ['crop', 'register']}
    });
    a.cropInput.followImage = false; // Inputs in this fixture are selected manually.
    a.WF.autoCrops = [{ply: 'old.ply'}];
    a.setOldResults();
    element('manualBoxClass').value = 'B';
    a.manualBox.enabled = true;
    a.bindManualBoxEditor();
    const canvas = element('boxesCanvas');
    const pointer = (x, y, extra = {}) => ({clientX: x, clientY: y, pointerId: 1, button: 0, preventDefault() {}, ...extra});
    canvas.onpointerdown(pointer(350, 250));
    canvas.onpointermove(pointer(150, 150));
    assert.equal(a.WF.livePrediction.images[0].detections.length, 1, 'draft must not modify data');
    canvas.onpointerup(pointer(150, 150));
    let boxes = a.WF.livePrediction.images[0].detections;
    assert.deepEqual(Array.from(boxes[1].xyxy), [400, 200, 1200, 600], 'CSS resized, reverse drag uses original pixels');
    assert.equal(boxes[1].source, 'manual');
    assert.equal(boxes[1].class_id, 1);
    assert.equal(boxes[0].confidence, .7, 'model detections remain intact');
    assert.equal(a.WF.autoCrops.length, 0);
    assert.equal(externalData.parts.length, 0);
    assert.equal(a.REG.zip, '');
    assert.equal(a.getCropKey(), '');
    assert.ok(draws.some(d => d.color === '#ffbd59'));
    assert.ok(a.buildDetection().includes('data-remove-box'));
    assert.ok(!a.buildDetection().includes('annotatedImage'), 'display one current editable result');

    const beforeCancel = boxes.length;
    canvas.onpointerdown(pointer(100, 120));
    canvas.onpointercancel();
    canvas.onpointerup(pointer(250, 200));
    assert.equal(boxes.length, beforeCancel, 'cancel creates no box');
    canvas.onpointerdown(pointer(100, 120));
    canvas.onkeydown({key: 'Escape'});
    canvas.onpointerup(pointer(250, 200));
    assert.equal(boxes.length, beforeCancel, 'escape creates no box');
    assert.throws(() => a.addManualBox([1, 1], [1.1, 5], 'B'));
    assert.throws(() => a.addManualBox([1, 1], [5, 5], '../invalid'));
    a.WF.inferenceBusy = true;
    assert.throws(() => a.addManualBox([1, 1], [5, 5], 'B'));
    a.WF.inferenceBusy = false;

    await a.runAutomaticCrop();
    assert.equal(requests.length, 1);
    assert.equal(requests[0].body.detections.length, 2, 'crop receives model and manual boxes');
    assert.equal(requests[0].body.detections[1].source, 'manual');
    assert.deepEqual(requests[0].body.detections[1].xyxy, [400, 200, 1200, 600]);
    assert.equal(a.WF.autoCrops.length, 2);
    assert.ok(a.readyCrops(), 'combined crops can proceed to registration');
    assert.ok(a.buildCrop().includes('手动补框'));
    a.WF.stage = 'detection';
    element('downloadBoxesJson').onclick();
    assert.deepEqual(downloads, ['boxes.json']);
    element('undoManualBox').onclick();
    assert.equal(boxes.length, 1);
    assert.equal(a.WF.autoCrops.length, 0, 'undo invalidates downstream output');

    a.addManualBox([-10, -10], [1700, 900], '自定义类别');
    assert.deepEqual(Array.from(boxes[1].xyxy), [0, 0, 1600, 800], 'clamp to image edges');
    assert.equal(boxes[1].class_id, -1);
    removeButtons = [{dataset: {removeBox: '1'}}];
    a.bindWorkflow();
    removeButtons[0].onclick();
    assert.equal(boxes.length, 1, 'remove selected manual box');
    removeButtons = [];

    // Delete model detections from the image, undo, then delete using the table.
    a.WF.autoCrops = [{ply: 'old.ply'}]; a.REG.zip = 'old';
    externalData.parts = [{name: 'old'}];
    a.bindManualBoxEditor();
    element('deleteBoxEnabled').onchange({target: {checked: true}});
    assert.equal(a.manualBox.enabled, false, 'delete and draw modes are exclusive');
    canvas.onpointerdown(pointer(87.5, 137.5));
    canvas.onpointerup(pointer(87.5, 137.5));
    assert.equal(boxes.length, 0, 'image click deletes a YOLO model box');
    assert.equal(a.WF.autoCrops.length, 0);
    assert.equal(externalData.parts.length, 0);
    assert.equal(a.REG.zip, '');
    assert.equal(a.undoDeletedBox(), true);
    assert.equal(boxes[0].confidence, .7, 'undo preserves original model confidence');
    assert.deepEqual(Array.from(boxes[0].xyxy), [100, 100, 200, 200]);
    canvas.onpointerdown(pointer(87.5, 137.5));
    canvas.onpointercancel();canvas.onpointerup(pointer(87.5, 137.5));
    assert.equal(boxes.length, 1, 'cancelled delete does nothing');
    canvas.onpointerdown(pointer(87.5, 137.5));
    canvas.onpointerup(pointer(120, 160));
    assert.equal(boxes.length, 1, 'drag is not interpreted as deletion');
    a.WF.inferenceBusy = true;
    assert.equal(a.deleteDetectionBox(0), false);
    a.WF.inferenceBusy = false;
    boxes.push({class_name:'nested', confidence:.5, xyxy:[120,120,160,160]});
    assert.equal(a.boxAtPoint([140,140]), 1, 'overlap chooses smallest box');
    boxes.pop();
    removeButtons = [{dataset: {removeBox: '0'}}];a.bindWorkflow();removeButtons[0].onclick();
    assert.equal(boxes.length, 0, 'table can delete model box');
    a.bindManualBoxEditor();element('undoDeletedBox').onclick();
    assert.equal(boxes.length, 1, 'UI undo restores last deleted box');
    removeButtons = [];

    a.WF.livePrediction = null; a.WF.boxes = null;
    a.addManualBox([10, 10], [100, 100], 'B');
    assert.equal(a.activeBoxData().images[0].detections.length, 1, 'works with no model results');
    assert.equal(a.activeBoxData().images[0].width, 1600);
    a.WF.detFile = file('different.png');
    assert.throws(() => a.addManualBox([10, 10], [100, 100], 'B'), 'refuse a mismatched image record');
    a.prepareDetectionImage();
    assert.equal(a.activeBoxData(), null, 'new image clears unrelated boxes');
    a.addManualBox([10, 10], [100, 100], 'B');
    assert.equal(a.activeBoxData().images[0].image_path, 'different.png');

    const directoryFile = (relative, text = '') => ({
        ...file(relative.split('/').pop()), webkitRelativePath: relative, text: async () => text
    });
    const report = marker => JSON.stringify({preview: {width: 1600, height: 800}, marker});
    a.WF.stage = 'crop';
    await a.loadCropSourceDirectory([
        directoryFile('run/fused_cloud1.ply'),
        directoryFile('run/registration_report.json', '\uFEFF' + report('run'))
    ]);
    assert.equal(a.WF.sourcePly.name, 'fused_cloud1.ply');
    assert.equal(a.WF.mappingReport.marker, 'run');
    assert.ok(a.WF.mappingName.includes('自动加载'));
    assert.ok(queued.length > 0, 'new bundle can trigger automatic cropping');
    assert.ok(a.buildCrop().includes('目录内点云'));

    // Multiple directories must use the selected PLY's sibling, never a parent/other report.
    await a.loadCropSourceDirectory([
        directoryFile('root/a/one.ply'), directoryFile('root/a/registration_report.json', report('a')),
        directoryFile('root/b/two.ply'), directoryFile('root/b/registration_report.json', report('b')),
        directoryFile('root/c/three.ply'), directoryFile('root/registration_report.json', report('wrong-parent'))
    ]);
    assert.equal(a.WF.sourcePly, null, 'ambiguous PLY directory requires choosing');
    await a.selectCropSource(a.cropInput.entries[1]);
    assert.equal(a.WF.sourcePly.name, 'two.ply');
    assert.equal(a.WF.mappingReport.marker, 'b');
    await a.selectCropSource(a.cropInput.entries[2]);
    assert.equal(a.WF.sourcePly.name, 'three.ply');
    assert.equal(a.WF.mappingReport, null, 'no sibling means no report');
    assert.equal(a.WF.mappingName, '');
    assert.ok(a.cropInput.status.includes('未找到'));

    await a.loadCropSourceDirectory([
        directoryFile('root/x/fused_cloud.ply'), directoryFile('root/y/fused_cloud.ply')
    ]);
    assert.equal(a.WF.sourcePly, null, 'duplicate default names must not choose an arbitrary run');

    await a.loadCropSourceDirectory([
        directoryFile('run/fused_cloud.ply'), directoryFile('run/other.ply'),
        directoryFile('run/registration_report.json', report('preferred'))
    ]);
    assert.equal(a.WF.sourcePly.name, 'fused_cloud.ply', 'unique conventional filename selected automatically');
    assert.equal(a.WF.mappingReport.marker, 'preferred');
    await a.loadManualCropMapping(directoryFile('invalid.json', '{}'));
    assert.equal(a.WF.mappingReport, null, 'malformed override clears old report');
    assert.ok(a.cropInput.status.includes('失败'));
    await a.loadManualCropMapping(directoryFile('manual.json', report('manual')));
    assert.equal(a.WF.mappingReport.marker, 'manual');

    let resolveOld;
    const oldRead = a.selectCropSource({key: 'old.ply', ply: file('old.ply'),
        reportFile: {name: 'registration_report.json', text: () => new Promise(resolve => {resolveOld = resolve;})}});
    assert.equal(a.WF.mappingReport, null, 'no stale report while loading');
    await a.selectCropSource({key: 'new.ply', ply: file('new.ply'),
        reportFile: directoryFile('registration_report.json', report('new'))});
    resolveOld(report('old'));
    await oldRead;
    assert.equal(a.WF.sourcePly.name, 'new.ply');
    assert.equal(a.WF.mappingReport.marker, 'new', 'late old report must not overwrite a new choice');
    const oldKey = a.currentCropKey();
    await a.selectCropSource({key: '', ply: file('standalone.ply')});
    assert.equal(a.WF.mappingReport, null, 'standalone picker never reuses a previous report');
    assert.notEqual(a.currentCropKey(), oldKey);
    await a.loadCropSourceDirectory([directoryFile('run/readme.txt')]);
    assert.equal(a.WF.sourcePly, null);
    assert.ok(a.cropInput.status.includes('没有 PLY'));
    return 'PASS: manual box workflow plus automatic sibling reports, multi-PLY selection, missing/invalid reports, BOM, race protection, and stale-result invalidation';
};

if (require.main === module) module.exports().then(console.log).catch(error => {console.error(error); process.exitCode = 1;});
