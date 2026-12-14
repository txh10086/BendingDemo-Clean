/* Move the existing controls once: their input values, IDs and handlers remain intact. */
(() => {
 const $=id=>document.getElementById(id),main=$('workbench'),layout=document.querySelector('.layout'),aside=layout.querySelector('aside'),article=layout.querySelector('article');
 const make=(tag,cls,html='')=>{const e=document.createElement(tag);e.className=cls;e.innerHTML=html;return e;};
 const icon=name=>'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+({scene:'M12 3 3 8v9l9 5 9-5V8zM3 8l9 5 9-5M12 13v9',parameters:'M3 6h18M3 12h18M3 18h18M8 3v6M16 9v6M9 15v6',evaluation:'M5 4v16h16M9 16v-4M13 16V8M17 16V5',fitting:'m15 3-4 4 2 4 4 2 4-4c1 8-6 10-10 7l-6 6-3-3 6-6C5 7 7 2 15 3',resources:'M6 3h10l4 4v14H6zM15 3v5h5M9 12h8M9 16h8'}[name]||'M4 4h16v16H4z')+'"/></svg>';
 document.body.classList.add('bc-workbench');
 const heading=document.querySelector('.heading'),headActions=document.querySelector('.head-actions'),header=document.querySelector('.brand-header');
 document.querySelector('.brand-product p').hidden=true;
 const tools=make('div','wb-header-actions');
 const imports=make('details','wb-menu','<summary>导入</summary><nav aria-label="导入"></nav>');imports.id='wb-import-menu';
 const importLabel=$('import').closest('label');importLabel.tabIndex=0;importLabel.setAttribute('role','button');importLabel.setAttribute('aria-label','导入任务 JSON');importLabel.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();$('import').click();}});imports.querySelector('nav').append(importLabel);
 const cloudButton=make('button','','点云 PLY 与气口姿态');cloudButton.id='wb-import-cloud';imports.querySelector('nav').append(cloudButton);
 const archiveLink=make('a','file-button','接头档案');archiveLink.href='/fitting-edit.html';imports.querySelector('nav').append(archiveLink);
 const exports=make('details','wb-menu','<summary>导出</summary><nav aria-label="导出"><b>当前方案</b><p id="wb-export-context">生成并检查方案后可导出</p></nav>');exports.id='wb-export-menu';
 const exportNav=exports.querySelector('nav');
 for(const id of ['json','csv','net-model','image','net-zip'])if($(id))exportNav.append($(id));
 const modelSingle=make('button','','装配模型 JSON');modelSingle.id='wb-single-model';modelSingle.onclick=()=>$('save-model').click();exportNav.append(modelSingle);
 exportNav.append(make('b','','比较与诊断'));
 const comparisonExport=make('button','','当前候选比较 JSON');comparisonExport.id='wb-comparison-export';comparisonExport.disabled=true;exportNav.append(comparisonExport,$('compare-export'));
 const diagnostic=make('button','','诊断与运行来源 JSON');diagnostic.id='wb-diagnostics';exportNav.append(diagnostic);
 tools.append(imports,$('save-input'),exports);header.append(tools);
 const resource=make('section','wb-resources','<h2>资料与工具</h2><p class="help">原档案与实验记录在各自页面中保留。</p>');resource.dataset.panel='resources';
 for(const a of [...headActions.querySelectorAll('a')])resource.append(a);
 for(const [text,url] of [['厂家目录','/fitting-catalogue.html'],['人工评审档案','/review.html']]){const a=make('a','file-button',text);a.href=url;resource.append(a);}
 aside.append(resource);heading.remove();
 const taskbar=make('div','wb-taskbar','<div class="wb-task-name"><strong id="wb-task-title">当前任务</strong><span id="wb-task-summary"></span></div>');
 const modes=document.querySelector('.mode-bar');modes.querySelector('span').hidden=true;$('mode-network').textContent='整网';taskbar.append(modes);
 const viewMode=make('div','wb-view-mode','<button id="wb-daily" class="active" aria-pressed="true">工作台</button><button id="wb-compare" aria-pressed="false">双视口对比</button>');taskbar.append(viewMode);
 const panelToggle=make('button','','参数面板');panelToggle.id='wb-parameters';taskbar.append(panelToggle);main.prepend(taskbar);
 const rail=make('nav','wb-rail');rail.setAttribute('aria-label','工作区工具');
 for(const [key,label] of [['scene','场景'],['parameters','参数'],['evaluation','评价'],['fitting','接头'],['resources','资料']]){const b=make('button','',icon(key)+'<span>'+label+'</span>');b.dataset.tool=key;b.setAttribute('aria-label',label);b.onclick=()=>key==='fitting'?openEditor():openPanel(key);rail.append(b);}
 layout.prepend(rail);
 const panelHead=make('div','wb-panel-head','<strong id="wb-panel-title">参数</strong><button id="wb-pin" aria-pressed="false">固定</button><button id="wb-close-panel" aria-label="收起面板">收起</button>');aside.prepend(panelHead);
 const scene=$('example').closest('section'),geometry=$('diameter').closest('section'),advanced=$('obstacles').closest('section');
 for(const e of [scene,$('network-controls')])e.dataset.panel='scene';
 for(const e of [geometry,advanced,document.querySelector('.algorithm-controls')])e.dataset.panel='parameters';
 $('evaluation-controls').dataset.panel='evaluation';
 const networkBudget=make('section','network-only','<h2>整网预算与布局</h2>');networkBudget.dataset.panel='parameters';networkBudget.append($('net-budget').closest('details'));aside.append(networkBudget);
 const pointCloud=$('point-cloud-controls');if(pointCloud){pointCloud.dataset.panel='scene';pointCloud.classList.add('wb-cloud-panel');}
 for(const h of aside.querySelectorAll('h2 > span'))h.remove();
 // Scene and parameter inputs remain direct descendants of the original aside.
 const algorithm=document.querySelector('.algorithm-controls');
 const algDetail=make('details','algorithm-settings','<summary>算法与搜索设置</summary>');
 const first=algorithm.querySelector('label[for="algorithm"]'),last=algorithm.querySelector('details');
 if(first&&last){let n=first;while(n){const next=n.nextSibling;algDetail.append(n);if(n===last)break;n=next;}algorithm.append(algDetail);}
 const resultHeader=document.querySelector('.result-header'),views=resultHeader.querySelector('.views');
 const layers=make('details','wb-menu wb-layers','<summary>图层与聚焦</summary><div class="wb-layers-content"></div>');
 layers.querySelector('div').append(document.querySelector('.scene-toolbar'),document.querySelector('.viewer-navigation'));views.append(layers);
 const fitButton=make('button','','调整接头');fitButton.id='wb-edit';fitButton.onclick=openEditor;views.append(fitButton);
 const stage=make('div','wb-stage');stage.id='wb-stage';const canvas=document.querySelector('.canvas-wrap');canvas.before(stage);stage.append(canvas);
 canvas.tabIndex=0;canvas.setAttribute('aria-label','三维场景，F聚焦，1三维，2俯视，3正视');
 const staleBanner=make('div','wb-stale','<strong>结果已过期</strong><span id="wb-stale-reason"></span><span>请重新生成；工程结果导出已停用。</span>');staleBanner.id='wb-stale';staleBanner.hidden=true;stage.prepend(staleBanner);
 const drawer=make('section','wb-drawer','<div class="wb-drawer-handle" role="separator" aria-label="调整结果区高度" aria-orientation="horizontal" tabindex="0"></div><header class="wb-results-head"><strong>结果与明细</strong><div class="wb-result-actions"><button id="wb-result-position">置于底部</button><button id="wb-result-expand" aria-pressed="false">放大结果</button></div></header><nav class="wb-result-tabs" role="tablist" aria-label="结果明细"></nav><div class="wb-drawer-content"></div>');drawer.id='wb-drawer';
 const tabBar=drawer.querySelector('nav'),content=drawer.querySelector('.wb-drawer-content');
 const panes={};for(const [key,label] of [['candidates','候选'],['tubes','管路明细'],['program','YBC'],['checks','检查与诊断'],['algorithms','算法对比']]){const b=make('button','',label);b.dataset.result=key;b.id='wb-tab-'+key;b.setAttribute('role','tab');b.onclick=()=>selectTab(key);tabBar.append(b);const p=make('div','wb-result-pane');p.id='wb-pane-'+key;p.setAttribute('role','tabpanel');p.setAttribute('aria-labelledby',b.id);b.setAttribute('aria-controls',p.id);content.append(p);panes[key]=p;}
 const fold=make('button','wb-fold','收起');fold.id='wb-fold';fold.onclick=()=>setFold(!drawer.classList.contains('is-folded'));drawer.querySelector('.wb-result-actions').append(fold);
 panes.candidates.append(document.querySelector('.candidate-bar'));
 const alt=make('details','','<summary>接法与走向类别</summary>');alt.append($('network-alternatives'));panes.candidates.append(alt);
 panes.tubes.append($('network-results'));if($('single-metrics'))panes.tubes.append($('single-metrics'));
 panes.program.append(document.querySelector('.program'));
 for(const el of [$('execution'),$('assembly-summary'),$('net-placement'),document.querySelector('article > .details')])if(el)panes.checks.append(el);
 const algo=document.querySelector('.comparison-disclosure');algo.open=true;panes.algorithms.append(algo);
 article.append(drawer);
 const dock=make('div','wb-actions','<div class="wb-state"><strong id="wb-state-label" aria-live="polite">未计算</strong><span id="wb-phase"></span></div><div class="wb-primary-actions"><button id="wb-open-evaluation">评价权重</button></div>');
 dock.querySelector('.wb-primary-actions').append($('net-cancel'),$('generate'));main.append(dock);
 const boundary=$('machine-boundary');boundary.textContent='仅供几何检查 · 尚未达到机床加工就绪';boundary.title='几何与间隙检查不等于现场加工验收；未模拟机头、夹具、回弹与逐步成形。machine_ready=false。';
 const footer=make('div','wb-statusbar');footer.append(boundary,document.querySelector('.edition'));main.append(footer);main.querySelector('footer')?.remove();
 let preferredPin=false,panel=null,panelReturn=null;try{preferredPin=localStorage.getItem('bending-bc-pin')==='true';}catch{}
 const panelNames={scene:'场景与气口',parameters:'规划参数',evaluation:'评价权重',resources:'资料与工具'};
 function openPanel(key,{force=false}={}){if(panel===key&&!force){closePanel();return;}panelReturn=document.activeElement;panel=key;layoutPanel();window.workbenchState.view({panel:key});}
 function closePanel(){panel=null;layoutPanel();panelReturn?.focus?.();}
 function layoutPanel(){const comparing=document.body.classList.contains('bc-comparing'),temporarilyCollapsed=preferredPin&&((comparing&&innerWidth<1600)||innerWidth<960);const show=panel||(!temporarilyCollapsed&&preferredPin?'parameters':null);aside.hidden=!show;layout.classList.toggle('has-panel',!!show);$('wb-panel-title').textContent=panelNames[show]||'参数';$('wb-pin').setAttribute('aria-pressed',String(preferredPin));$('wb-pin').textContent=preferredPin?'已固定':'固定';$('wb-parameters').textContent=temporarilyCollapsed&&!panel?'参数已暂时收起':'参数面板';for(const el of aside.querySelectorAll(':scope > [data-panel]'))el.classList.toggle('wb-panel-hidden',el.dataset.panel!==show);for(const b of rail.querySelectorAll('[data-tool]')){b.classList.toggle('active',b.dataset.tool===show);b.setAttribute('aria-pressed',String(b.dataset.tool===show));}}
 $('wb-pin').onclick=()=>{preferredPin=!preferredPin;try{localStorage.setItem('bending-bc-pin',String(preferredPin));}catch{}if(!preferredPin)panel=panel||'parameters';layoutPanel();};
 $('wb-close-panel').onclick=closePanel;panelToggle.onclick=()=>openPanel('parameters');$('wb-open-evaluation').onclick=()=>openPanel('evaluation');
 cloudButton.onclick=()=>{imports.open=false;window.pointCloudWorkbench?.open?.()||openPanel('scene',{force:true});if(pointCloud){pointCloud.open=true;pointCloud.scrollIntoView({block:'nearest'});}};
 function openEditor(){if(document.body.classList.contains('bc-comparing'))window.comparisonWorkbench?.close();const b=$('main-fitting-start');if(b&&!b.disabled)b.click();else{$('message').textContent='请先生成或恢复一套有效整网方案，再调整接头。';}}
 function selectTab(key){for(const [k,p] of Object.entries(panes))p.hidden=k!==key;for(const b of tabBar.querySelectorAll('[data-result]')){b.classList.toggle('active',b.dataset.result===key);b.setAttribute('aria-selected',String(b.dataset.result===key));b.tabIndex=b.dataset.result===key?0:-1;}setFold(false);}
 // Size the result pane from the available work area, never from candidate count.
 const handle=drawer.querySelector('.wb-drawer-handle'),positionButton=$('wb-result-position'),expandButton=$('wb-result-expand');
 let preferredDock='auto',preferredWidth=0,preferredHeight=0,expanded=false,resize=null,layoutFrame=0;
 try{preferredDock=localStorage.getItem('bending-results-position')||'auto';preferredWidth=Number(localStorage.getItem('bending-results-width'))||0;preferredHeight=Number(localStorage.getItem('bending-results-height'))||0;}catch{}
 const clamp=(value,lo,hi)=>Math.max(lo,Math.min(hi,value));
 function persistResultSize(){try{localStorage.setItem('bending-results-position',preferredDock);localStorage.setItem('bending-results-width',String(preferredWidth));localStorage.setItem('bending-results-height',String(preferredHeight));}catch{}}
 function bodyClass(name,value){if(document.body.classList.contains(name)!==value)document.body.classList.toggle(name,value);}
 function setFold(value){drawer.classList.toggle('is-folded',value);if(value)expanded=false;fold.textContent=value?'展开结果':'收起';fold.setAttribute('aria-expanded',String(!value));updateResultLayout();}
 function queueResultLayout(){if(!layoutFrame)layoutFrame=requestAnimationFrame(()=>{layoutFrame=0;updateResultLayout();});}
 function updateResultLayout(){
  const exclusive=document.body.classList.contains('network-editing')||document.body.classList.contains('bc-comparing'),folded=drawer.classList.contains('is-folded'),width=article.clientWidth,canSide=width>=1100;
  if(exclusive)expanded=false;
  const side=!exclusive&&!expanded&&!folded&&canSide&&preferredDock!=='bottom',focus=expanded&&!exclusive&&!folded;
  bodyClass('bc-results-side',side);bodyClass('bc-results-expanded',focus);
  positionButton.hidden=!canSide||folded||focus;positionButton.textContent=side?'置于底部':'置于右侧';
  expandButton.hidden=folded;expandButton.textContent=focus?'返回三维':'放大结果';expandButton.setAttribute('aria-pressed',String(focus));
  handle.setAttribute('aria-orientation',side?'vertical':'horizontal');handle.setAttribute('aria-label',side?'调整结果区宽度':'调整结果区高度');
  if(exclusive||focus||folded)return;
  let size,minimum,maximum;
  if(side){minimum=380;maximum=Math.min(width-460,width*.6);size=clamp(preferredWidth||width*.42,minimum,maximum);const value=size+'px';if(article.style.getPropertyValue('--results-width')!==value)article.style.setProperty('--results-width',value);}
  else{const used=[...article.children].filter(e=>e!==stage&&e!==drawer&&getComputedStyle(e).display!=='none').reduce((n,e)=>n+e.getBoundingClientRect().height,0),available=Math.max(0,article.clientHeight-used);maximum=Math.max(0,available-Math.min(180,available*.48));minimum=Math.min(190,maximum);size=clamp(preferredHeight||available*.48,minimum,maximum);const value=size+'px';if(drawer.style.getPropertyValue('--drawer-height')!==value)drawer.style.setProperty('--drawer-height',value);}
  handle.setAttribute('aria-valuemin',String(Math.round(minimum)));handle.setAttribute('aria-valuemax',String(Math.round(maximum)));handle.setAttribute('aria-valuenow',String(Math.round(size)));handle.setAttribute('aria-valuetext',Math.round(size)+'像素');
 }
 positionButton.onclick=()=>{preferredDock=document.body.classList.contains('bc-results-side')?'bottom':'side';persistResultSize();updateResultLayout();};
 expandButton.onclick=()=>{expanded=!expanded;updateResultLayout();};
 handle.addEventListener('pointerdown',e=>{if(e.button!==0)return;e.preventDefault();const rect=drawer.getBoundingClientRect();resize={x:e.clientX,y:e.clientY,width:rect.width,height:rect.height,side:document.body.classList.contains('bc-results-side')};handle.setPointerCapture(e.pointerId);document.body.classList.add('bc-resizing-results');});
 handle.addEventListener('pointermove',e=>{if(!resize)return;if(resize.side)preferredWidth=resize.width+resize.x-e.clientX;else preferredHeight=resize.height+resize.y-e.clientY;updateResultLayout();});
 function endResize(){if(!resize)return;resize=null;document.body.classList.remove('bc-resizing-results');persistResultSize();}
 for(const event of ['pointerup','pointercancel','lostpointercapture'])handle.addEventListener(event,endResize);
 handle.addEventListener('keydown',e=>{const side=document.body.classList.contains('bc-results-side'),keys=side?['ArrowLeft','ArrowRight']:['ArrowUp','ArrowDown'];if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home'].includes(e.key))return;e.preventDefault();e.stopPropagation();if(!keys.includes(e.key)&&e.key!=='Home')return;if(side)preferredWidth=e.key==='Home'?0:drawer.getBoundingClientRect().width+(e.key===keys[0]?24:-24);else preferredHeight=e.key==='Home'?0:drawer.getBoundingClientRect().height+(e.key===keys[0]?24:-24);updateResultLayout();persistResultSize();});
 tabBar.addEventListener('keydown',e=>{const buttons=[...tabBar.querySelectorAll('[data-result]')],index=buttons.indexOf(e.target);if(index<0||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;e.preventDefault();e.stopPropagation();const next=e.key==='Home'?0:e.key==='End'?buttons.length-1:(index+(e.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;selectTab(buttons[next].dataset.result);buttons[next].focus();});
 new ResizeObserver(queueResultLayout).observe(article);
 new MutationObserver(queueResultLayout).observe(document.body,{attributes:true,attributeFilter:['class']});
 window.addEventListener('resize',queueResultLayout);
 selectTab('candidates');layoutPanel();queueResultLayout();
 function summary(){const network=window.networkWorkbench?.active(),e=$(network?'net-example':'example');$('wb-task-title').textContent=(network?window.networkWorkbench?.taskName():window.bendingPage?.taskName())||e?.selectedOptions?.[0]?.textContent||'自定义任务';$('wb-task-summary').textContent=`Φ${$('diameter').value} / R${$('radius').value} · 设备间隙 ${$('clearance').value} mm${$('pipe-gap').value===''?'':' / 管间 '+$('pipe-gap').value+' mm'} · ${$('algorithm').selectedOptions[0]?.textContent?.split(' · ')[0]||'—'} / ${$(network?'net-budget':'time-limit').value} s`;$('wb-single-model').hidden=network;$('wb-single-model').disabled=$('save-model').disabled||!window.workbenchState.canExport();$('wb-edit').hidden=!network;}
 const states={idle:'未计算',queued:'等待计算',running:'计算中',cancelling:'正在取消',completed:'计算结束',cancelled:'已取消',failed:'计算失败',interrupted:'任务中断'};
 let lastAnnouncement='';
 function updateState(){const s=window.workbenchState.value,isBusy=['queued','running','cancelling'].includes(s.lifecycle),isStale=s.validity==='stale'&&!isBusy;document.body.classList.toggle('bc-result-stale',isStale);$('wb-stale').hidden=!isStale;$('wb-stale-reason').textContent=s.reason;const label=isStale?'结果过期':s.validity==='valid'&&s.lifecycle==='completed'?'几何检查通过':states[s.lifecycle]||'待验证';if(lastAnnouncement!==label){$('wb-state-label').textContent=label;lastAnnouncement=label;}$('wb-state-label').dataset.state=isStale?'stale':s.validity;$('wb-phase').textContent=isBusy?`${s.lifecycle==='cancelling'?'已请求取消，等待计算停止':'实际阶段：'+({queued:'排队',search:'候选搜索',finished:'结果汇总'}[s.stage]||'管路计算')} · ${(s.elapsed/1000).toFixed(1)} s`:s.reason;$('wb-export-context').textContent=window.workbenchState.canExport()?'当前已验证方案；仅供几何检查':'当前方案不可导出：'+label;for(const id of ['json','csv','image','net-model','net-zip'])if($(id))$(id).title=window.workbenchState.canExport()?'导出当前已验证方案':'当前状态不可导出工程结果';summary();}
 window.addEventListener('workbench-state-change',updateState);window.addEventListener('network-workbench-change',summary);document.addEventListener('change',summary);
 window.addEventListener('resize',layoutPanel);window.addEventListener('comparison-mode-change',()=>{panel=null;layoutPanel();});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'){for(const m of document.querySelectorAll('.wb-menu[open]'))m.open=false;if(panel)closePanel();}if(e.ctrlKey&&e.key==='Enter'&&!$('generate').disabled){e.preventDefault();$('generate').click();}if(!canvas.contains(document.activeElement)||/INPUT|TEXTAREA|SELECT/.test(e.target.tagName))return;const v=window.sceneViewer;if(e.key.toLowerCase()==='f'){e.preventDefault();v?.focusRoute();}if(['1','2','3'].includes(e.key)){e.preventDefault();v?.setView({'1':'iso','2':'top','3':'front'}[e.key]);}});
 document.addEventListener('click',e=>{for(const m of document.querySelectorAll('.wb-menu[open]'))if(!m.contains(e.target))m.open=false;});
 diagnostic.onclick=()=>{const context=window.networkWorkbench?.active()?window.networkWorkbench.resultContext?.():window.bendingPage?.context?.();save('planning_diagnostics.json',JSON.stringify({schema_version:'workbench-diagnostics/1.0',machine_ready:false,view_state:window.workbenchState.value,source:context?.source,result:context?.result||null},null,2),'application/json');};
 window.workbenchLayout={openPanel,closePanel,selectTab,refresh:()=>{summary();updateState();layoutPanel();}};updateState();
})();
