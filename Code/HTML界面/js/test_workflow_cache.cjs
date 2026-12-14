const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');

module.exports = async function () {
    const stored = new Map();
    const indexedDB = {open() {
        const request = {};
        queueMicrotask(() => {
            request.result = {close() {}, transaction() {
                const transaction = {objectStore() {return {
                    get(key) {const result = {}; queueMicrotask(() => {result.result = stored.get(key); result.onsuccess(); transaction.oncomplete();}); return result;},
                    put(value, key) {const result = {}; queueMicrotask(() => {stored.set(key, value); result.onsuccess(); transaction.oncomplete();}); return result;}
                };}};
                return transaction;
            }};
            request.onsuccess();
        });
        return request;
    }};
    const elements = new Map();
    const element = id => {
        if (!elements.has(id)) elements.set(id, {textContent:'', value:'', style:{}, replaceChildren() {}, appendChild() {}});
        return elements.get(id);
    };
    let rawSource = null;
    const sandbox = vm.createContext({indexedDB, queueMicrotask() {},
        window:{addEventListener() {}},
        document:{getElementById:element, querySelectorAll:()=>[]},
        DATA:{parts:[],frame:'test'}, schedule() {},
        setCropRawSource(file) {rawSource = file;},
        btoa: s => Buffer.from(s,'binary').toString('base64')
    });
    let workflow = fs.readFileSync(path.join(__dirname, 'workflow.js'), 'utf8');
    const end = workflow.lastIndexOf('})();');
    workflow = workflow.slice(0,end) + 'globalThis.api={REG,WF,saveTemplateCache,restoreTemplateCache,readTemplateDirectory,cachedTemplatePayload,selectCropSource};' + workflow.slice(end);
    new vm.Script(workflow).runInContext(sandbox);
    const a = sandbox.api;
    await new Promise(resolve => setImmediate(resolve));
    let reads = 0;
    const file = {name:'A.ply', webkitRelativePath:'templates/A/A.ply', arrayBuffer: async () => {reads++; return new Uint8Array([1,2,3]).buffer;}};
    const geo = {name:'geo_center.json', webkitRelativePath:'templates/A/geo_center.json', text:async ()=>'[[0,0,0,1,0,0,0]]'};
    await a.readTemplateDirectory([file,geo]);
    await a.saveTemplateCache();
    assert.equal(stored.get('registrationTemplates').templates[0].ply,file);
    assert.equal(a.REG.templates.length,1);
    a.REG.mode='shared';a.REG.sharedCategory='A';await a.saveTemplateCache();
    // Simulate a new page instance using the same persistent store.
    const second = vm.createContext({...sandbox, document:{getElementById:element,querySelectorAll:()=>[]}});
    new vm.Script(workflow).runInContext(second);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(second.api.REG.templates[0].ply,file);
    assert.equal(second.api.REG.mode,'shared');
    assert.equal(second.api.REG.sharedCategory,'A');
    const [encoded1, encoded2] = await Promise.all([a.cachedTemplatePayload(file),a.cachedTemplatePayload(file)]);
    assert.equal(encoded1,'AQID');assert.equal(encoded1,encoded2);assert.equal(reads,1);
    await a.readTemplateDirectory([{name:'bad.ply'}]);
    assert.equal(a.REG.templates[0].ply,file,'invalid replacement preserves selected templates');
    assert.equal(stored.get('registrationTemplates').templates[0].ply,file);
    await a.selectCropSource({key:'fused.ply',ply:file});
    assert.equal(rawSource,file,'cropping shares exact File reference with 3D');

    const viewer=fs.readFileSync(path.join(__dirname,'registration_viewer.js'),'utf8');
    const rawCode=viewer.slice(viewer.indexOf('const parsedRawCache='),viewer.indexOf('\nfunction refreshRegistrationParts()'));
    let parses=0;
    const rawElements=new Map();
    const rawElement=id=>{if(!rawElements.has(id))rawElements.set(id,{value:'m',textContent:'',innerHTML:'',checked:true,querySelectorAll:()=>[]});return rawElements.get(id);};
    const rawVm=vm.createContext({
        byId:rawElement,document:{querySelectorAll:()=>[]},esc:String,
        rawClouds:[],sourceRawFiles:[],loadToken:0,selected:-1,poseDrag:null,
        rebuildPoints() {},rebuildPoses() {},fit() {},schedule() {},showDetails() {},
        parsePlyFile: async file=>{parses++;return {name:file.name,count:30};}
    });
    new vm.Script(rawCode+'\nglobalThis.api={setCropRawSource,syncCropRawCloud,cachedRawCloud};').runInContext(rawVm);
    rawVm.api.setCropRawSource(file);
    await rawVm.api.syncCropRawCloud();await rawVm.api.syncCropRawCloud();
    assert.equal(parses,1,'switching workflow tabs must not parse PLY again');
    assert.equal(rawVm.rawClouds[0].name,'A.ply');
    const other={name:'new.ply'};rawVm.api.setCropRawSource(other);
    assert.equal(rawVm.rawClouds.length,0,'new source immediately removes old cloud');
    await rawVm.api.syncCropRawCloud();assert.equal(parses,2);
    rawVm.api.setCropRawSource(file);await rawVm.api.syncCropRawCloud();
    assert.equal(parses,2,'previous source reuses parsed memory cache');
    rawVm.api.setCropRawSource(null);assert.equal(rawVm.rawClouds.length,0);
    return 'PASS: crop-to-3D File reuse, parsed cloud cache, template restore/mode, single template read, invalid replacement protection';
};
if(require.main===module)module.exports().then(console.log).catch(e=>{console.error(e);process.exitCode=1;});
