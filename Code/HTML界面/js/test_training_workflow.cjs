const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function(){
    const elements=new Map(),requests=[],timers=[],metrics=[],downloaded=[];
    const element=id=>{if(!elements.has(id))elements.set(id,{value:'',textContent:'',type:'text',files:[],disabled:false,contains:()=>false,style:{},click(){downloaded.push(this.download);},remove(){}});return elements.get(id);};
    let modelUsed=null,refreshes=0,focusRestored=0;
    const job={id:'a'.repeat(32),state:'running',config:{epochs:2},output:'E:/Code/训练结果/test/output',headers:['epoch','train/box_loss','metrics/mAP50(B)'],rows:[{epoch:'1','train/box_loss':'1.5','metrics/mAP50(B)':'0.2'}],completed_epochs:1,log:'epoch one',artifacts:[],best_available:false};
    const sandbox=vm.createContext({
        document:{getElementById:element,querySelectorAll:()=>[],body:{appendChild(){}},createElement:()=>element('link')},
        WorkflowTraining:{dataset:[],backendUrl:'http://127.0.0.1:8766',active:true,refresh(){refreshes++;},setMetrics:(h,r)=>metrics.push([h,r]),setDataset(){},useModel:m=>modelUsed=m},
        setTimeout:fn=>{timers.push(fn);return timers.length;},clearTimeout(){},localStorage:{setItem(){},getItem:()=>null},
        URL:{createObjectURL:()=>'',revokeObjectURL(){}},Blob:require('node:buffer').Blob,Uint8Array,AbortSignal,
        atob:s=>Buffer.from(s,'base64').toString('binary'),btoa:s=>Buffer.from(s,'binary').toString('base64'),
        fetch:async(url,options)=>{const body=options?.body?JSON.parse(options.body):{};requests.push({url,body});let data;
            if(url.endsWith('/api/health'))data={capabilities:['train','train_continue'],device:'CPU'};
            else if(url.endsWith('/start'))data={job:JSON.parse(JSON.stringify(job))};
            else if(url.endsWith('/status'))data={job:JSON.parse(JSON.stringify(job))};
            else if(url.endsWith('/cancel'))data={job:{...job,state:'cancelled'}};
            else if(url.endsWith('/artifact'))data={name:body.name,data_base64:Buffer.from('file').toString('base64')};
            else if(url.endsWith('/use'))data={model:{name:'trained_best.pt',task:'detect'}};
            else if(url.endsWith('/continue'))data={job:{...job,id:'b'.repeat(32),state:'running',config:{...job.config,epochs:156},completed_epochs:0,rows:[],continuation:{parent_id:body.id,checkpoint:body.checkpoint,prior_total_epochs:94}}};
            return {ok:true,json:async()=>data};
        }
    });
    let source=fs.readFileSync(path.join(__dirname,'training_workflow.js'),'utf8');
    source=source.replace('return {render,bind};','return {render,bind,state,start,poll,cancel,useBest,download,connect,continueTraining};');
    new vm.Script(source).runInContext(sandbox);const a=sandbox.TrainingWorkflow;
    element('trainingForm').contains=()=>true;
    sandbox.document.activeElement={id:'startTraining',tagName:'BUTTON'};
    a.state.options.data_path='E:/dataset/data.yaml';await a.start();
    assert.ok(refreshes>=2,'focused start button must not block immediate rendering');
    assert.equal(requests.filter(r=>r.url.endsWith('/start')).length,1);
    assert.equal(a.state.job.state,'running');assert.ok(timers.length);
    assert.equal(metrics.at(-1)[1].length,1);
    let html=a.render('<p>offline</p>');assert.ok(html.includes('正在训练'));assert.ok(html.includes('训练 / 验证损失'));assert.ok(html.includes('Precision / Recall / mAP'));
    assert.ok(html.includes('一键开始训练"')===false);assert.ok(html.includes('停止训练'));
    await a.start();assert.equal(requests.filter(r=>r.url.endsWith('/start')).length,1,'no duplicate active training');
    await a.cancel();assert.equal(a.state.job.state,'cancelled');
    job.state='completed';job.rows.push({epoch:'2','train/box_loss':'1.1','metrics/mAP50(B)':'0.4'});job.completed_epochs=2;job.best_available=true;job.artifacts=['results.png','best.pt'];
    const input=element('trainEpochs');Object.assign(input,{id:'trainEpochs',tagName:'INPUT',value:'250',selectionStart:1,selectionEnd:2,focus(){focusRestored++;},setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;}});sandbox.document.activeElement=input;
    const beforePoll=refreshes;
    await a.poll();assert.ok(refreshes>beforePoll,'typing in a form must not freeze status updates');assert.ok(focusRestored>0);assert.equal(input.value,'250');assert.equal(input.selectionStart,1);sandbox.document.activeElement=null;
    assert.equal(a.state.job.completed_epochs,2);assert.ok(a.state.images['results.png'].startsWith('data:image/png'));
    assert.ok(a.render('').includes('training-result-image'));
    await a.useBest();assert.equal(modelUsed.name,'trained_best.pt');
    await a.download('best.pt');assert.ok(downloaded.includes('best.pt'));
    job.last_available=true;job.config.epochs=250;job.completed_epochs=94;job.early_stopped=true;job.finish_reason='连续 50 轮未提升，最佳轮次为 44。';
    await a.poll();
    assert.ok(a.render('').includes('已早停（正常完成）'));
    assert.ok(a.render('').includes('继续训练（新阶段）'));
    a.state.continueOptions={checkpoint:'last.pt',additional_epochs:156,patience:0,lr0:.001};
    await a.continueTraining();
    const continued=requests.find(r=>r.url.endsWith('/continue'));
    assert.equal(continued.body.additional_epochs,156);assert.equal(continued.body.patience,0);
    assert.equal(continued.body.id,'a'.repeat(32));assert.equal(a.state.job.id,'b'.repeat(32));
    assert.ok(a.render('').includes('累计训练量 94 / 250'));
    a.state.options.dataset_mode='upload';a.state.job=null;a.state.files=[];await a.start();assert.ok(a.state.message.includes('选择包含'));
    // Unsupported service returns a useful message and does not start a job.
    sandbox.fetch=async()=>({ok:true,json:async()=>({capabilities:['predict']})});await a.connect();assert.ok(a.state.message.includes('旧版服务'));
    return 'PASS: one-click training, job polling/plots/curves, stop, duplicate protection, download/model handoff, missing data and old-service messages';
};
if(require.main===module)module.exports().then(console.log).catch(e=>{console.error(e);process.exitCode=1;});
