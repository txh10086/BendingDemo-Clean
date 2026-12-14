/* Portable, offline registration project: latest poses + full-resolution PLY files. */
'use strict';
(()=>{
    const A=RegistrationArchive,FORMAT='point-cloud-registration-project',VERSION=1;
    const visibility=['showScene','showModel','showRaw','showAxes','showRings','showGlobal','showLabels','axesOnTop'];
    const status=message=>{byId('registrationProjectStatus').textContent=message;};
    const json=value=>JSON.stringify(value,null,2)+'\n';
    const clean=value=>JSON.parse(JSON.stringify(value));
    let busy=false;
    function viewSnapshot(){return {selected:DATA.parts[selected]?.name||null,visibility:Object.fromEntries(visibility.map(id=>[id,byId(id).checked])),axisLength,pointSize,rawUnits:byId('rawUnits').value,center:center.slice(),rotation:rotation.slice(),pan:pan.slice(),zoom,depthRange};}
    function validMatrix(m){
        if(!Array.isArray(m)||m.length!==16||!m.every(Number.isFinite)||Math.max(Math.abs(m[12]),Math.abs(m[13]),Math.abs(m[14]),Math.abs(m[15]-1))>1e-7)throw Error('工程位姿矩阵无效');
        const columns=[0,1,2].map(k=>[m[k],m[4+k],m[8+k]]);
        for(let i=0;i<3;i++)for(let j=0;j<3;j++)if(Math.abs(columns[i].reduce((s,v,k)=>s+v*columns[j][k],0)-(i===j?1:0))>1e-5)throw Error('工程位姿不是刚体旋转');
        if(columns[0].reduce((s,v,k)=>s+v*cross(columns[1],columns[2])[k],0)<.99999)throw Error('工程位姿包含反射');
        return m;
    }
    function poseMetadata(value){
        const out=clean(value),matrix=validMatrix(out.geo_matrix);
        const pose=PoseEditing.fields(matrix);out.geo_pose=pose;out.tmm=pose.translation_mm;out.q=pose.quaternion_wxyz;out.rpy=pose.rpy_deg;
        if(typeof out.quality_passed!=='boolean')throw Error('工程缺少质量状态');
        for(const k of ['score','fit','support','rmse'])if(out[k]!=null&&!Number.isFinite(out[k]))throw Error('工程质量指标无效');
        if(out.manual_adjusted){out.quality_passed=false;for(const k of ['score','fit','support','rmse'])out[k]=null;}
        return out;
    }
    function validView(view,names){
        if(!view)return null;
        for(const [key,length] of [['center',3],['rotation',4],['pan',2]])if(!Array.isArray(view[key])||view[key].length!==length||!view[key].every(Number.isFinite))throw Error('工程视图参数无效：'+key);
        if(Math.abs(Math.hypot(...view.rotation)-1)>1e-5||!Number.isFinite(view.zoom)||view.zoom<=0||view.zoom>1e8||!Number.isFinite(view.depthRange)||view.depthRange<=0)throw Error('工程相机参数无效');
        if(!Number.isFinite(view.axisLength)||view.axisLength<.01||view.axisLength>.08||!Number.isFinite(view.pointSize)||view.pointSize<1||view.pointSize>6)throw Error('工程坐标轴或点大小无效');
        if(!view.visibility||visibility.some(id=>typeof view.visibility[id]!=='boolean'))throw Error('工程图层设置无效');
        if(view.selected!=null&&!names.has(view.selected))throw Error('工程选中的工件不存在');
        return view;
    }
    async function fullPartFile(part,kind,wf,legacy){
        if(part[kind==='scene'?'projectSceneFile':'projectModelFile'])return A.bytes(part[kind==='scene'?'projectSceneFile':'projectModelFile']);
        if(part[kind+'_ply_base64'])return A.fromBase64(part[kind+'_ply_base64']);
        if(kind==='scene'){
            const crop=wf.crops.find(c=>c.ply.replace(/\.ply$/i,'')===part.name);
            if(crop)return crop.file?A.bytes(crop.file):A.fromBase64(crop.ply_base64);
        }
        if(kind==='model'&&legacy){const archive=await legacy();if(archive?.files.has(part.name+'/aligned_template.ply'))return archive.get(part.name+'/aligned_template.ply');}
        throw Error(part.name+' 缺少完整'+(kind==='scene'?'裁剪':'配准模板')+'点云。旧页面只有采样预览，请用新版页面重新运行配准后导出。');
    }
    async function createProject(){
        if(poseDrag)finishPoseHandle(false);
        const wf=WorkflowProject.capture();if(wf.busy)throw Error('请等待检测、裁剪或配准完成后再导出。');
        if(!DATA.parts.length)throw Error('当前没有可导出的配准位姿。');
        const sourceFiles=[...new Set([wf.sourcePly,...sourceRawFiles].filter(Boolean))];
        if(!sourceFiles.length)throw Error('请先在点云裁剪页选择原始融合点云，或在 3D 页加载原始 PLY 后再导出完整工程。');
        const manifest={format:FORMAT,version:VERSION,created_at:new Date().toISOString(),units:'meters',pose_convention:'geometry-center to scene; column vectors; Rz(yaw) Ry(pitch) Rx(roll)',frame:DATA.frame,halcon:DATA.halcon,parts:[],crops:[],raw:[],items:clean(wf.items||[]),view:viewSnapshot(),mapping:wf.mappingReport?'registration_report.json':null,boxes:wf.boxes?'boxes.json':null};
        const entries=[];let legacyPromise=null;
        const legacy=()=>{if(!legacyPromise)legacyPromise=wf.zip?A.readZip(A.fromBase64(wf.zip)):Promise.resolve(null);return legacyPromise;};
        const cropNames=new Set();
        for(let i=0;i<DATA.parts.length;i++){
            const part=DATA.parts[i],prefix='parts/'+String(i+1).padStart(3,'0'),metadata=PoseEditing.snapshot(part),baseline=clean(PoseEditing.state(part).original);
            validMatrix(metadata.geo_matrix);validMatrix(baseline.geo_matrix);
            status('正在收集完整点云 '+(i+1)+' / '+DATA.parts.length+'：'+part.name);
            const scene=await fullPartFile(part,'scene',wf,legacy),model=await fullPartFile(part,'model',wf,legacy);
            A.plyHeader(scene);A.plyHeader(model);
            const changed=PoseEditing.changed(part,baseline),aligned=changed?A.transformPly(model,PoseEditing.modelTransform(part)):model;
            const sceneEntry=prefix+'/cropped_scene.ply',modelEntry=prefix+'/aligned_template.ply',baselineEntry=changed?prefix+'/baseline_aligned_template.ply':modelEntry;
            entries.push({name:sceneEntry,data:scene},{name:modelEntry,data:aligned});if(changed)entries.push({name:baselineEntry,data:model});
            manifest.parts.push({name:part.name,metadata,baseline,scene:sceneEntry,model:modelEntry,baseline_model:baselineEntry});
            const crop=wf.crops.find(c=>c.ply.replace(/\.ply$/i,'')===part.name);
            manifest.crops.push({ply:crop?.ply||part.name+'.ply',detection:crop?.detection||null,point_count:A.plyHeader(scene).count,file:sceneEntry});cropNames.add(crop?.ply||part.name+'.ply');
            await new Promise(resolve=>setTimeout(resolve,0));
        }
        for(const crop of [...wf.crops,...(DATA.unmatched_crops||[])]){
            if(cropNames.has(crop.ply))continue;cropNames.add(crop.ply);
            const data=crop.file?await A.bytes(crop.file):A.fromBase64(crop.ply_base64),entry='crops/'+String(manifest.crops.length+1).padStart(3,'0')+'.ply';
            const header=A.plyHeader(data);entries.push({name:entry,data});manifest.crops.push({ply:crop.ply,detection:crop.detection||null,point_count:header.count,file:entry});
        }
        for(let i=0;i<sourceFiles.length;i++){
            const file=sourceFiles[i],entry='raw/'+String(i+1).padStart(3,'0')+'.ply';
            manifest.raw.push({name:file.name,file:entry,units:file===wf.sourcePly?'m':byId('rawUnits').value,is_crop_source:file===wf.sourcePly});entries.push({name:entry,data:file});
        }
        if(wf.mappingReport)entries.push({name:manifest.mapping,data:json(wf.mappingReport)});
        if(wf.boxes)entries.push({name:manifest.boxes,data:json(wf.boxes)});
        entries.push({name:'poses.json',data:json({frame:DATA.frame,units:'meters',parts:manifest.parts.map(p=>({name:p.name,...p.metadata})),registration_items:manifest.items})},{name:'poses.csv',data:buildPoseCsv(DATA.parts,DATA.frame)});
        entries.push({name:'README.txt',data:'Registration project v1\nImport this ZIP using the viewer Import Project button.\nmanifest.json maps PLY paths to names. XYZ: meters. CSV: mm/degrees.\naligned_template.ply reflects current edited poses. baseline_aligned_template.ply preserves the original result when edited.\nRaw and cropped PLY files retain their original bytes. Manual poses need independent quality validation.\n'});
        entries.unshift({name:'manifest.json',data:json(manifest)});
        const blob=await A.writeZip(entries,(i,total)=>status('正在打包工程 '+i+' / '+total+'…'));
        return {blob,manifest};
    }
    function fileName(name,fallback){return typeof name==='string'&&name&&!/[\\/\x00-\x1F]/.test(name)?name:fallback;}
    function sample(values,max=50000){if(values.length/3<=max)return values;const out=new Float32Array(max*3),count=values.length/3;for(let i=0;i<max;i++){const source=Math.round(i*(count-1)/(max-1))*3;out.set(values.subarray(source,source+3),i*3);}return out;}
    async function readProject(file){
        const archive=await A.readZip(file),manifest=await archive.json('manifest.json');
        if(manifest.format!==FORMAT||manifest.version!==VERSION||manifest.units!=='meters')throw Error('不是支持的配准工程 ZIP（需要工程版本 1）。');
        if(typeof manifest.frame!=='string'||!Array.isArray(manifest.parts)||!manifest.parts.length||!Array.isArray(manifest.raw)||!manifest.raw.length||!Array.isArray(manifest.crops)||!Array.isArray(manifest.items))throw Error('工程清单不完整');
        for(const item of manifest.items){if(!item||typeof item.name!=='string'||item.candidates!=null&&!Array.isArray(item.candidates)||item.candidates?.some(c=>!c||!Number.isFinite(c.halcon_score)||typeof c.quality_passed!=='boolean'))throw Error('工程配准摘要格式无效');}
        const names=new Set();for(const part of manifest.parts){if(typeof part.name!=='string'||!part.name||names.has(part.name))throw Error('工件名称为空或重复');names.add(part.name);}
        validView(manifest.view,names);
        const files=new Map(),rawParsed=new Map();
        async function getFile(entry,name){if(!files.has(entry))files.set(entry,new File([await archive.get(entry)],fileName(name,'cloud.ply'),{type:'application/octet-stream'}));return files.get(entry);}
        const parts=[];
        for(let i=0;i<manifest.parts.length;i++){
            const item=manifest.parts[i],metadata=poseMetadata(item.metadata),baseline=poseMetadata(item.baseline);
            if(!metadata.manual_adjusted&&PoseEditing.changed(metadata,baseline))throw Error('工程位姿与原始位姿状态不一致');
            status('正在校验工件 '+(i+1)+' / '+manifest.parts.length+'：'+item.name);
            const sceneFile=await getFile(item.scene,item.name+'.ply'),modelFile=await getFile(item.baseline_model,'baseline_aligned_template.ply');
            const scene=await parsePlyFile(sceneFile,1),model=await parsePlyFile(modelFile,1);
            if(item.model!==item.baseline_model){const current=await parsePlyFile(await getFile(item.model,'aligned_template.ply'),1);if(current.count!==model.count)throw Error('配准模板顶点数与基准模型不一致');}
            const part={...metadata,name:item.name,scene:sample(scene.positions),model:sample(model.positions),scene_count:scene.count,model_count:model.count,projectSceneFile:sceneFile,projectModelFile:modelFile};
            PoseEditing.restoreOriginal(part,baseline);parts.push(part);
            await new Promise(resolve=>setTimeout(resolve,0));
        }
        const raw=[];
        for(const item of manifest.raw){
            if(!['m','mm'].includes(item.units))throw Error('原始点云单位无效');
            const file=await getFile(item.file,item.name),scale=item.units==='mm'?.001:1,cloud=await parsePlyFile(file,scale);
            raw.push({file,cloud,scale,is_crop_source:!!item.is_crop_source});rawParsed.set(file,new Map([[scale,Promise.resolve(cloud)]]));
        }
        if(raw.filter(item=>item.is_crop_source).length>1)throw Error('工程中重复定义了裁剪原始点云');
        const crops=[],cropNames=new Set();
        for(const item of manifest.crops){
            if(typeof item.ply!=='string'||cropNames.has(item.ply))throw Error('裁剪文件名重复或无效');cropNames.add(item.ply);
            const file=await getFile(item.file,item.ply),header=A.plyHeader(await A.bytes(file));
            if(header.count&&!manifest.parts.some(part=>part.scene===item.file))await parsePlyFile(file,1);
            crops.push({ply:item.ply,detection:item.detection,point_count:header.count,file});
        }
        const mappingReport=manifest.mapping?await archive.json(manifest.mapping):null;
        if(mappingReport&&(!mappingReport.preview||!Number.isSafeInteger(mappingReport.preview.width)||!Number.isSafeInteger(mappingReport.preview.height)))throw Error('工程映射报告无效');
        // Read every referenced auxiliary file before changing the live document state.
        if(manifest.boxes)await archive.json(manifest.boxes);
        await archive.json('poses.json');await archive.get('poses.csv');
        return {manifest,parts,raw,crops,mappingReport,rawParsed};
    }
    function installProject(project){
        if(poseDrag)finishPoseHandle(true);
        const {manifest,parts,raw,crops,mappingReport,rawParsed}=project,source=raw.find(item=>item.is_crop_source)?.file||null;
        setCropRawSource(source);
        DATA.parts=parts;DATA.frame=manifest.frame;DATA.halcon=manifest.halcon;DATA.registration_items=manifest.items;DATA.unmatched_crops=[];
        rawClouds=raw.map(item=>item.cloud);sourceRawFiles=raw.map(item=>item.file);cropRawLoaded=source;
        for(const [file,scales] of rawParsed)parsedRawCache.set(file,scales);
        byId('rawUnits').value=manifest.view?.rawUnits||'m';showRawList();
        byId('rawStatus').textContent='已从工程恢复 '+raw.length+' 个完整原始点云，共 '+raw.reduce((sum,item)=>sum+item.cloud.count,0).toLocaleString()+' 点。';
        byId('error').style.display='none';refreshRegistrationParts();
        WorkflowProject.restore({sourcePly:source,mappingReport,crops,items:manifest.items});
        if(manifest.view){
            const view=manifest.view;for(const id of visibility)byId(id).checked=view.visibility[id];
            axisLength=view.axisLength;pointSize=view.pointSize;byId('axisLength').value=String(axisLength*1000);byId('axisValue').textContent=(axisLength*1000)+' mm';byId('pointSize').value=String(pointSize);byId('pointValue').textContent=pointSize+' px';
            selectPart(parts.findIndex(part=>part.name===view.selected));
            center=view.center.slice();targetRotation=view.rotation.slice();targetPan=view.pan.slice();targetZoom=view.zoom;depthRange=view.depthRange;settleCamera();schedule();
        }else{selectPart(-1);}
        byId('poseEditStatus').textContent='已恢复工程位姿（含手动调整）；“恢复原始配准位姿”使用工程保存的 HALCON 基准。';
    }
    async function operation(action){
        if(busy)return;
        if(WorkflowProject.capture().busy){status('请等待检测、裁剪或配准完成后再操作工程。');return;}
        busy=true;const mask=document.createElement('div');mask.style.cssText='position:fixed;inset:0;z-index:10000;background:#080d1888;display:flex;align-items:center;justify-content:center;cursor:wait;color:white;';mask.textContent='正在处理配准工程，请稍候…';document.body.appendChild(mask);
        byId('exportRegistrationProject').disabled=true;byId('importRegistrationProject').disabled=true;
        try{await action();}catch(error){status('工程操作失败：'+error.message);}
        finally{mask.remove();busy=false;byId('exportRegistrationProject').disabled=false;byId('importRegistrationProject').disabled=false;}
    }
    byId('exportRegistrationProject').onclick=()=>operation(async()=>{
        const {blob,manifest}=await createProject(),url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;link.download='registration_project_'+new Date().toISOString().replace(/[:.]/g,'-')+'.zip';document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
        status('已导出工程：'+manifest.parts.length+' 个位姿，'+manifest.crops.length+' 个裁剪点云，'+manifest.raw.length+' 个原始点云。');
    });
    byId('importRegistrationProject').onchange=e=>{
        const file=e.target.files[0];e.target.value='';if(!file)return;
        operation(async()=>{const project=await readProject(file);installProject(project);status('已导入 '+project.parts.length+' 个工件、完整点云和保存的视图。');});
    };
    globalThis.RegistrationProject={createProject,readProject,installProject};
})();
