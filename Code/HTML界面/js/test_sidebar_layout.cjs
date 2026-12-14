const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function(){
    const elements=new Map(),storage=new Map();let renders=0;
    function make(id){
        const classes=new Set(),attributes={};
        return {id,hidden:false,title:'',innerHTML:'',scrollTop:0,offsetTop:0,tagName:'DIV',children:[],
            classList:{toggle(name,on){if(on)classes.add(name);else classes.delete(name);},contains:name=>classes.has(name)},
            setAttribute(name,value){attributes[name]=value;},getAttribute:name=>attributes[name],appendChild(child){this.children.push(child);}};
    }
    const get=id=>{if(!elements.has(id))elements.set(id,make(id));return elements.get(id);};
    const code=fs.readFileSync(path.join(__dirname,'sidebar_layout.js'),'utf8');
    const sandbox=vm.createContext({document:{getElementById:get,createElement:()=>make('button')},
        localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)},schedule(){renders++;}});
    new vm.Script(code).runInContext(sandbox);
    const api=sandbox.RegistrationSidebar,app=get('appShell'),aside=get('registrationSidebar'),content=get('registrationSidebarContent'),rail=get('registrationSidebarRail'),toggle=get('toggleRegistrationSidebar');
    assert.equal(aside.hidden,false);assert.equal(content.hidden,false);assert.equal(rail.hidden,true);
    assert.equal(rail.children.length,9);assert.equal(toggle.getAttribute('aria-expanded'),'true');
    content.scrollTop=420;toggle.onclick();
    assert.equal(api.collapsed,true);assert.equal(content.hidden,true);assert.equal(rail.hidden,false);
    assert.ok(app.classList.contains('sidebar-collapsed'));assert.equal(toggle.getAttribute('aria-expanded'),'false');
    for(const stage of ['dataset','training','detection','crop']){
        api.setStage(stage);assert.equal(aside.hidden,true);assert.ok(app.classList.contains('workflow-page'));
    }
    api.setStage('registration');assert.equal(aside.hidden,false);assert.equal(api.collapsed,true);
    assert.equal(app.classList.contains('workflow-page'),false);
    toggle.onclick();assert.equal(content.scrollTop,420,'restore sidebar scroll position');
    toggle.onclick();
    const quality=get('sidebarQuality');quality.tagName='DETAILS';quality.offsetTop=900;content.offsetTop=100;
    rail.children[8].onclick();assert.equal(api.collapsed,false);assert.equal(quality.open,true);assert.equal(content.scrollTop,792);
    assert.equal(storage.get('viewer-registration-sidebar-collapsed'),'false');
    api.setCollapsed(true);
    new vm.Script(code).runInContext(sandbox);assert.equal(sandbox.RegistrationSidebar.collapsed,true,'remember collapsed state after refresh');
    assert.ok(renders>5,'resize/render requested on layout changes');
    const html=fs.readFileSync(path.join(__dirname,'..','registration_viewer.html'),'utf8');
    const css=fs.readFileSync(path.join(__dirname,'..','css','registration_viewer.css'),'utf8');
    assert.ok(html.includes('<link rel="stylesheet" href="css/registration_viewer.css">'));
    assert.ok(css.includes('.app.workflow-page{grid-template-columns:0 minmax(0,1fr)}'));
    assert.ok(css.includes('#registrationSidebar[hidden]{display:none}'));
    assert.ok(css.includes('#registrationView,#flowView{grid-column:2;grid-row:3}'));
    const workflow=fs.readFileSync(path.join(__dirname,'workflow.js'),'utf8');
    assert.ok(workflow.includes('RegistrationSidebar.setStage(stage)'));
    return 'PASS: sidebar only on registration, compact icon rail, expand/scroll targets, persisted preference, canvas redraw and full-width workflow layout';
};
if(require.main===module)module.exports().then(console.log).catch(e=>{console.error(e);process.exitCode=1;});
