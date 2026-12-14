const isManufacturerCatalogue=value=>['instrumentation-316-rt/3.0','swagelok-316-rt/2.0','swagelok-316-rt/1.0'].includes(value);
/* Network workbench. Geometry, verification and authoritative ranking stay on the server. */
(() => {
 const byId=id=>document.getElementById(id), set=(id,value)=>byId(id).textContent=value;
 const names={tee:'等径三通',cross:'四通',union:'直通',elbow:'90°弯头',manifold2:'一进二出分配块',manifold4:'一进四出分配块',manifold6:'一进六出分配块',plug:'堵头'};
 const profiles={balanced:'均衡',shortest:'长度最短',length_bends:'长度与弯数',material:'省料',bends:'少弯',fittings:'少接头',angles:'少大角度',neat:'装配规整',compact:'贴近设备'};
 const keys=['length','bends','fittings','connections','large_c','large_b'],weightNames=['长度','弯数','实物接头','连接点','总C与最大C','大转管B'],balanced=[35,25,15,5,10,10];
 const connectionLength=m=>m.connection_length_mm??m.length_mm;
 const fittingCount=m=>m.fitting_count;
 const fittingText=m=>fittingCount(m)+' 接头'+((m.port_elbow_count||m.port_straight_count||m.port_tee_count)?'（'+(m.port_straight_count||0)+' 气口直通 / '+(m.port_elbow_count||0)+' 气口弯头'+(m.port_tee_count?' / '+m.port_tee_count+' 直装三通':'')+'）':'');
 let active=false,task={},netExamples=[],baselineDefaults=null,baselineRecommendations={},netResult=null,netSelected=null,pipe=null,model=null,normalized=null;
 let weightCache=null;const modeWeightCaches={single:null,network:null};
 let jobId=null,revision=0,running=false,stopCompare=false,runs=[],loadTicket=0,rankTicket=0,previewTimer=null,viewBind=null;
 let manualEditing=false,manualCase=null;
 const notify=()=>window.dispatchEvent(new CustomEvent('network-workbench-change'));
 const modeBar=document.createElement('div');modeBar.className='mode-bar';
 modeBar.innerHTML='<button id="mode-single" class="active">单管</button><button id="mode-network">多气口网络</button><span>按气路组连接 · 每根管独立制造</span>';
 document.querySelector('.heading').after(modeBar);
 const aside=document.querySelector('aside'),oldSections=[...aside.children];
 oldSections[1].classList.add('single-only');oldSections[3].classList.add('single-only');
 const section=document.createElement('section');section.id='network-controls';section.hidden=true;
 section.innerHTML=`
 <h2><span>01</span> 气口与网络布局</h2>
 <label for="net-example">网络示例场景</label><select id="net-example"></select><p id="net-example-help" class="help"></p><button id="net-defaults">采用本场景推荐参数</button><p class="help">切换场景保留已修改的工艺、搜索和评价设置；单管与网络各自记住输入。导入任务按文件完整替换。</p>
 <label for="net-fitting-catalog">接头目录</label><select id="net-fitting-catalog"><option value="instrumentation-316-rt/3.0">Swagelok + Hy-Lok · 含直装三通</option><option value="swagelok-316-rt/2.0">Swagelok 316 · STEP模型</option><option value="swagelok-316-rt/1.0">Swagelok 316 · 旧VRML模型</option><option value="illustrative-fittings/1.0">历史示意库 · 保留原任务规格</option></select><p id="net-catalog-help" class="help"></p><label class="check-label"><input id="net-direct-tee" type="checkbox" checked>自动比较设备口直装三通（8 mm / Rc1/4）</label><a href="/fitting-catalogue.html" target="_blank" rel="noopener">查看22个厂家三维模型与尺寸 ↗</a>
 <div class="section-title"><b>气口表</b><button id="net-add-port">＋气口</button></div>
 <p class="help">同组允许连通；每组 2—8 口。轴线朝外，与气体流向无关。每个气口可选直通、比较口上弯头或必须使用弯头。厂家模式下直出也安装实物直通，管外径与设备Rc规格分别选择。未核实的设备气口先用项目默认，按图纸调整。</p>
 <div class="port-table"><table><thead><tr><th>气口 / 组 / 规格</th><th>X / Y / Z mm</th><th>朝外轴线</th><th>插入 / 直段 mm</th><th></th></tr></thead><tbody id="net-ports"></tbody></table></div>
 <details><summary>接头库与锁定布局</summary><p class="help">厂家尺寸由型号确定，仅可覆盖最小直段和维护间距；历史示意库保留原尺寸编辑。自由布局接头为等径三通，RT直通和弯头安装在设备口。姿态为24种正交旋转。</p>
 <div id="net-fitting-kinds" class="kind-options"></div>
 <label for="net-fitting-specs">尺寸覆盖 JSON</label><textarea id="net-fitting-specs" rows="3" spellcheck="false">{}</textarea>
 <div class="pair"><div><label for="net-lock-kind">接头类型</label><select id="net-lock-kind"></select></div><div><label for="net-lock-id">编号</label><input id="net-lock-id" value="T"></div>
 <div><label for="net-lock-center">中心 x,y,z</label><input id="net-lock-center" value="0,-480,220"></div><div><label for="net-lock-group">气路组</label><input id="net-lock-group" value="G1"></div></div>
 <label for="net-lock-rotation">姿态（局部 X/Y/Z 对应全局轴）</label><select id="net-lock-rotation"></select>
 <button id="net-add-lock">加入锁定接头</button>
 <label for="net-locks">锁定接头 JSON</label><textarea id="net-locks" rows="3" spellcheck="false">[]</textarea>
 <label for="net-connections">指定接法 JSON（留空 [] 自动连线）</label><textarea id="net-connections" rows="3" spellcheck="false">[]</textarea>
 <p class="help">孔位写法 T/0、T/1 等。三通孔序为 −X、+X、+Y；四通再加 −Y；分配块为进孔 0 和各出孔。锁定位置和姿态保持不动。</p></details>
 <details><summary>设备场景、已有管路与长度约束</summary>
 <label for="net-scene">设备场景 JSON（{} 为无设备）</label><textarea id="net-scene" rows="3" spellcheck="false">{}</textarea>
 <label for="net-obstacles">附加障碍 / 维护禁入区 JSON</label><textarea id="net-obstacles" rows="3" spellcheck="false">[]</textarea>
 <label for="net-capsules">已装管路胶囊体 JSON</label><textarea id="net-capsules" rows="3" spellcheck="false">[]</textarea>
 <label for="net-limits">可选机床 / 下料约束 JSON</label><textarea id="net-limits" rows="2" spellcheck="false">{}</textarea></details>
 <details open><summary>整网预算与布局范围</summary>
 <label for="net-strategy">接头布局策略</label><select id="net-strategy"><option value="baseline">原有布局枚举（对照）</option><option value="feedback">管路反馈优化</option></select>
 <label class="check-label"><input type="checkbox" id="net-joint"> 联合调整接头位置与方向</label><p class="help">当前基线默认开启。按气口精确对齐联合调整接头，并保持锁定接头和安装区约束。</p>
 <p class="help">反馈优化交替探索安装区和调整已有方案，比较接头位置、方向与气口接法。厂家目录在找到完整管网后增加局部比较机会，自动比较直通和90°弯头。全部方案接受同一套检查；锁定接头保持固定。</p><div class="pair">
 <div><label for="net-budget">整网预算 s</label><input id="net-budget" type="number" min=".1" max="1800" value="300"></div>
 <div><label for="net-layouts">最多布局</label><input id="net-layouts" type="number" min="1" max="256" value="12"></div>
 <div><label for="net-beam">中间组合</label><input id="net-beam" type="number" min="1" max="16" value="8"></div>
 <div><label for="net-step">布局网格 mm</label><input id="net-step" type="number" min="5" max="100" value="20"></div></div>
 <label for="net-bounds">搜索范围 JSON（[] 自动向外扩展 150 mm）</label><textarea id="net-bounds" rows="2" spellcheck="false">[]</textarea>
 <label for="net-mounts">接头安装区 JSON（[] 不限制安装区）</label><textarea id="net-mounts" rows="4" spellcheck="false">[]</textarea>
 <label for="net-escape">其他设备口出管空间预留 mm</label><input id="net-escape" type="number" min="0" max="300" value="0">
 <p class="help">安装区约束该组自动接头的中心；上侧、下侧等区域交替搜索。锁定接头保持原位。</p>
 <label class="check-label"><input type="checkbox" id="net-first-solution"> 找到首个完整且通过检查的网络后停止</label>
 <p class="help">顶部时限是每根管的首轮搜索与路线适配预算；单管超时后可加时重试，仍计入此处的整网总预算（最高 1800 s），并受当前布局时限约束。手动重算继承原任务预算，先保留仍合格的旧管路，再比较少量局部替换。最多布局包含调整后的布局；关闭“首解停止”后继续搜索其它布局。</p></details>
 <button id="net-preview" class="layout-button">更新布局预览</button><button id="net-cancel" disabled>取消计算 / 对比</button>
 `;
 oldSections[0].after(section);
 const evaluation=document.createElement('section');evaluation.id='evaluation-controls';
 evaluation.innerHTML=`<h2><span>04</span> 方案评价与偏好</h2><label class="check-label"><input type="checkbox" id="single-evaluation"> 单管启用多指标排序</label>
 <select id="eval-profile" aria-label="评价偏好"></select><div class="pair"><div><label for="eval-c">C 参考角 / 大弯统计阈值 °</label><input id="eval-c" type="number" value="90" min="1" max="179"></div><div><label for="eval-b">后续 B 阈值 °</label><input id="eval-b" type="number" value="60" min="1" max="180"></div></div>
 <label for="eval-regularity">装配规整权重 %</label><input id="eval-regularity" type="number" min="0" max="90" value="0"><p class="help">按设备坐标轴衡量斜直段和非90°弯；规整权重占总分，其余权重按剩余比例分配。0%保留原评价。外形规整不代表已满足支撑或维护工艺。</p>
 <label for="eval-compactness">贴近设备权重 %</label><input id="eval-compactness" type="number" min="0" max="90" value="0"><p class="help">一半权重衡量整体外凸与离设备距离，一半衡量相对管路两端的局部外绕。两项均限幅，总影响不超过所设权重；外绕是软偏好，必要的避障绕行仍可采用。与规整权重合计不超过90%。无设备包络时此项不生效；设备包络不含维护禁区、已有管路和新接头。</p><details><summary>其余指标相对权重 %</summary><div id="eval-weights" class="pair"></div></details><p class="help">每个管材弯按2R＋最短净直段折算基础代价，与长度使用同一尺度；这是选路偏好，不代表加工工时。实际弯数不变。接头代价包含设备气口成品弯头，成品弯头不算管材弯曲工步。C 代价计算总弯角与最大单弯角；尖角另按超出90°的弯曲角平方扣分，120°增加1次等效弯曲负担，随原弯数权重计价。</p><p class="help">分数越低越优。首道 B 是初始定位角，单列展示；后续 B 按超出参考角的幅度连续扣分。改变偏好重排已保存候选；改变几何需重新规划。历史档案保留原值；恢复比较或切换偏好按当前口径计算，不改写存档。</p><p id="eval-note" class="help"></p>`;
 aside.append(evaluation);
 for(const [k,n] of Object.entries(profiles))byId('eval-profile').add(new Option(n,k));
 keys.forEach((k,i)=>{const box=document.createElement('div');box.innerHTML='<label for="weight-'+k+'">'+weightNames[i]+'</label><input id="weight-'+k+'" type="number" min="0" max="100" step="1" value="'+balanced[i]+'">';byId('eval-weights').append(box);});
 for(const [k,n] of Object.entries(names)){if(k==='plug')continue;
  byId('net-lock-kind').add(new Option(n,k));
  const label=document.createElement('label');label.className='check-label';label.innerHTML='<input id="net-kind-'+k+'" type="checkbox" data-kind="'+k+'" checked> '+n;byId('net-fitting-kinds').append(label);
 }
 const panel=document.createElement('section');panel.id='network-results';panel.hidden=true;
 panel.innerHTML=`<div class="section-title"><h2>整网与管件明细</h2><div><button id="net-zip" disabled>导出整网 ZIP</button><button id="net-model" disabled>导出模型 JSON</button></div></div>
 <div id="net-diagnostics" role="status"></div><div id="net-coverage" class="assembly-summary"></div><div id="net-metrics" class="metric-grid"></div><details><summary>其余指标</summary><div id="net-extra-metrics" class="metric-grid"></div></details><p id="net-reason" class="help"></p><div id="net-contributions" class="score-bars"></div>
 <div class="table-scroll"><table><thead><tr><th>管件</th><th>气路</th><th>连接孔位</th><th>长度 mm</th><th>弯数</th><th>实际算法</th></tr></thead><tbody id="net-tubes"></tbody></table></div>
 <details><summary>接头清单与整网检查</summary><div id="net-bom"></div><div id="net-checks" class="checks"></div></details>
 <details id="net-search-details"><summary>布局优化过程与耗时</summary><p id="net-profile-summary" class="help"></p>
 <div class="table-scroll"><table><thead><tr><th>布局 / 来源</th><th>调整</th><th>管件进度</th><th>评价分</th><th>耗时 s</th><th>结果</th></tr></thead><tbody id="net-search-trace"></tbody></table></div>
 <p class="help">评价分只对完整通过检查的网络有效。耗时按阶段独占时间展示；原生搜索已包含在进程耗时内。导出 ZIP 包含布局轨迹、计时与复测输入。</p></details>
 <label for="net-pipe">查看独立管件（也可点击三维管件）</label><select id="net-pipe"></select><p id="net-pipe-info" class="help"></p>`;
 document.querySelector('.program').before(panel);
 const alternatives=document.createElement('section');alternatives.id='network-alternatives';alternatives.hidden=true;
 alternatives.innerHTML='<div class="section-title"><h2>接法与走向对比</h2><span id="net-diversity"></span></div><p class="help">按接头结构和安装区域展示代表方案；相同结构中长度变化不足 2% 且弯数相同的细微变体，可在下方全部候选中查看。小图来自实际中心线，统一比例，点击切换三维方案。</p><div id="net-representatives"></div>';
 document.querySelector('.stats').after(alternatives);
 const singleMetrics=document.createElement('div');singleMetrics.id='single-metrics';singleMetrics.className='assembly-summary';singleMetrics.hidden=true;
 const placement=document.createElement('div');placement.id='net-placement';placement.hidden=true;placement.className='placement-comparison';
 placement.innerHTML='<div class="section-title"><b>接头位置前后对比</b><div><button id="net-show-initial">初始完整解</button><button id="net-show-best">当前偏好推荐</button><label><input type="checkbox" id="net-overlay" checked> 叠加原位置与移动箭头</label></div></div><p id="net-placement-summary"></p><details><summary>接头坐标、位移与姿态</summary><div class="table-scroll"><table><thead><tr><th>接头 / 状态</th><th>初始 XYZ mm</th><th>当前 XYZ mm</th><th>ΔX / ΔY / ΔZ mm</th><th>移动 mm</th><th>姿态</th></tr></thead><tbody id="net-placement-rows"></tbody></table></div></details><p class="help">青色线框为原位置，红箭头为移动方向。基准是本次首个完整网络；评分包含接法、接头和管路共同变化，不是同预算算法对照。</p>';
 document.querySelector('.scene-toolbar').before(placement);
 document.querySelector('.program').before(singleMetrics);
 const algoChooser=document.createElement('details');algoChooser.id='net-compare-options';algoChooser.hidden=true;
 algoChooser.innerHTML='<summary>选择参与对比的算法</summary><div id="net-compare-kinds" class="kind-options"></div><p class="help">逐项使用同一输入、种子和整网预算；公共直连检查单独记录。比较结果只代表本次运行。</p>';
 document.querySelector('.comparison .help').after(algoChooser);
 const json=id=>JSON.parse(byId(id).value),number=id=>{if(!byId(id).value.trim())throw Error('数值不能为空');const n=Number(byId(id).value);if(!Number.isFinite(n))throw Error('数值无效');return n;};
 const format=(v,n=2)=>v==null?'—':Number(v).toFixed(n);
 const call=async(url,body)=>{if(url==='/api/network/jobs'&&body!==undefined)await window.checkBackend();return window.bendingData.request(url,body);};
 const error=e=>set('message',e.message);
 function weightSignature(){return JSON.stringify([byId('eval-profile').value,...keys.map(k=>byId('weight-'+k).value)]);}
 function cfg(){const w=Object.fromEntries(keys.map(k=>[k,number('weight-'+k)]));if(Object.values(w).reduce((a,b)=>a+b,0)<=0)throw Error('权重不能全为零');const c={profile:byId('eval-profile').value,large_c_deg:number('eval-c'),large_b_deg:number('eval-b'),regularity_weight:number('eval-regularity')/100,compactness_weight:number('eval-compactness')/100};if(c.regularity_weight+c.compactness_weight>.90000001)throw Error('规整与贴近设备权重合计不能超过90%');if(weightCache?.signature===weightSignature()){if(weightCache.weights)c.weights=weightCache.weights;}else c.weights=w;return c;}
 function applyConfig(c={}){byId('eval-profile').value=c.profile||'balanced';preset();byId('eval-regularity').value=100*(c.regularity_weight??(c.profile==='neat'?.35:0));byId('eval-compactness').value=100*(c.compactness_weight??(c.profile==='compact'?.4:0));byId('eval-c').value=c.large_c_deg??90;byId('eval-b').value=c.large_b_deg??60;if(c.weights)keys.forEach(k=>byId('weight-'+k).value=+(c.weights[k]*100).toFixed(3));weightCache={signature:weightSignature(),weights:c.weights};}
 function profileWeights(profile){if(profile==='shortest'||profile==='length_bends')return Object.fromEntries(keys.map((k,i)=>[k,(profile==='shortest'?[1,0,0,0,0,0]:[.6,.4,0,0,0,0])[i]]));const base=balanced.map(v=>v/100),target={material:[0],bends:[1],fittings:[2],angles:[4,5]}[profile];const t=target?target.reduce((s,i)=>s+base[i],0):0;return Object.fromEntries(keys.map((k,i)=>[k,target?base[i]*(target.includes(i)?.7/t:.3/(1-t)):base[i]]));}
 function preset(){let w=Object.values(profileWeights(byId('eval-profile').value)).map(v=>100*v);keys.forEach((k,i)=>byId('weight-'+k).value=+w[i].toFixed(3));byId('eval-regularity').value=byId('eval-profile').value==='neat'?35:0;byId('eval-compactness').value=byId('eval-profile').value==='compact'?40:0;weightCache={signature:weightSignature(),weights:null};}
 function addPort(p={}){
  const tr=document.createElement('tr');const id=p.id||'U'+byId('net-ports').children.length;
  const outlet=p.scan_contact_mode==='installed_outlet';tr.dataset.installed=String(outlet);
  for(const [field,values] of [['identity',[id,p.group||'G1',p.connection_spec||('tube-'+byId('diameter').value)]],['position',p.position||[0,-480,220]],['axis',p.axis||[1,0,0]],['ends',[p.insertion_mm??0,p.min_straight_mm??25]]]){
   const td=document.createElement('td');values.forEach((v,i)=>{const x=document.createElement('input');x.value=v;x.dataset.field=field;x.dataset.index=i;x.setAttribute('aria-label',id+' '+({identity:['编号','气路组','连接规格'],position:['X','Y','Z'],axis:['朝外X','朝外Y','朝外Z'],ends:['插入深度','端部直段']}[field][i]));if(field!=='identity')x.type='number';if(outlet&&(field==='position'||field==='axis'||(field==='ends'&&i===0)))x.readOnly=true;x.addEventListener('input',invalidateNetwork);td.append(x);});tr.append(td);
  }
  const adapter=document.createElement('select');adapter.dataset.field='adapter';adapter.setAttribute('aria-label',id+' 端口转接');adapter.add(new Option('直出','direct'));adapter.add(new Option('比较口上弯头','auto'));adapter.add(new Option('必须用口上弯头','required'));adapter.value=p.adapter||'direct';adapter.onchange=invalidateNetwork;tr.children[0].append(adapter);
  const thread=document.createElement('select');thread.dataset.field='port_thread';thread.className='manufacturer-port';thread.setAttribute('aria-label',id+' Rc气口螺纹');for(const value of ['Rc1/4','Rc3/8','Rc1/2'])thread.add(new Option(value,value));thread.value=p.port_thread||({'8':'Rc1/4','10':'Rc3/8','12':'Rc1/2'}[p.diameter_mm||String(p.connection_spec||'').replace('tube-','')||byId('diameter').value]||'Rc1/4');
  const engagement=document.createElement('input');engagement.type='number';engagement.min='0';engagement.step='.1';engagement.dataset.field='thread_engagement_mm';engagement.className='manufacturer-port';engagement.setAttribute('aria-label',id+' 螺纹旋入参考深度');engagement.title='螺纹旋入参考深度 mm，需按实际安装确认';engagement.value=p.thread_engagement_mm??({'Rc1/4':6,'Rc3/8':6.4,'Rc1/2':8.2}[thread.value]);
  engagement.oninput=()=>{engagement.dataset.edited='true';invalidateNetwork();};thread.onchange=()=>{const extra=JSON.parse(tr.dataset.extra);extra.port_thread_basis='explicit';tr.dataset.extra=JSON.stringify(extra);if(!engagement.dataset.edited)engagement.value={'Rc1/4':6,'Rc3/8':6.4,'Rc1/2':8.2}[thread.value];invalidateNetwork();};
  if(outlet){adapter.disabled=true;adapter.options[0].textContent='已装接头 · +Z 出管';const label=document.createElement('span');label.className='help';label.textContent=[p.label,p.pose_source?.registration?.质量状态].filter(Boolean).join(' · ');tr.children[0].append(label);}
  tr.children[0].append(thread);const caption=document.createElement('span');caption.className='manufacturer-port help';caption.textContent='螺纹旋入参考 mm';tr.children[3].append(caption,engagement);
  for(const el of [thread,engagement,caption])el.hidden=outlet||!isManufacturerCatalogue(byId('net-fitting-catalog').value);
  const td=document.createElement('td'),b=document.createElement('button');b.textContent='×';b.setAttribute('aria-label','删除气口 '+id);b.onclick=()=>{tr.remove();invalidateNetwork();};td.append(b);tr.append(td);tr.dataset.extra=JSON.stringify({label:p.label,owner:p.owner,port_thread_basis:p.port_thread_basis,pose_source:p.pose_source,pose_quaternion_wxyz:p.pose_quaternion_wxyz,scan_contact_mode:p.scan_contact_mode,socket_contact_mm:p.socket_contact_mm});byId('net-ports').append(tr);
 }
 function readTask(){
  const ports=[...byId('net-ports').children].map(tr=>{const read=(field,numeric)=>[...tr.querySelectorAll('[data-field="'+field+'"]')].map(x=>{if(!x.value.trim())throw Error('气口表不能留空');return numeric?Number(x.value):x.value.trim();});
   const id=read('identity'),position=read('position',true),axis=read('axis',true),ends=read('ends',true);return {...JSON.parse(tr.dataset.extra),id:id[0],group:id[1],connection_spec:id[2],position,axis,insertion_mm:ends[0],min_straight_mm:ends[1],adapter:tr.querySelector('[data-field=adapter]').value,...(tr.dataset.installed!=='true'&&isManufacturerCatalogue(byId('net-fitting-catalog').value)?{port_thread:tr.querySelector('[data-field=port_thread]').value,thread_engagement_mm:Number(tr.querySelector('[data-field=thread_engagement_mm]').value)}:{})};});
  const p={name:task.name||'自定义多气口网络',schema_version:'tube-network/1.0',ports,algorithm:byId('algorithm').value||'network_baseline',routing_style:byId('routing-style').value,
   diameter_mm:number('diameter'),wall_mm:number('wall'),radius_mm:number('radius'),min_straight_mm:number('straight'),clearance_mm:number('clearance'),
   fitting_specs:json('net-fitting-specs'),locked_fittings:json('net-locks'),connections:json('net-connections'),capsules:json('net-capsules'),machine_limits:json('net-limits'),
   planner_options:{...Object.fromEntries(Object.entries(task.planner_options||{}).filter(([k])=>['search_method','search_pruning','max_search_work'].includes(k))),seed:number('seed'),time_limit_s:number('time-limit'),max_iterations:number('iterations'),grid_step_mm:number('grid-step'),attempts:number('attempts')},
   network_options:{effort_policy:task.network_options?.effort_policy||'adaptive',layout_strategy:byId('net-strategy').value,joint_pose_search:byId('net-joint').checked,time_limit_s:number('net-budget'),max_layouts:number('net-layouts'),beam_width:number('net-beam'),layout_step_mm:number('net-step'),allow_kinds:[...byId('net-fitting-kinds').querySelectorAll('input:checked')].map(x=>x.dataset.kind)},evaluation:cfg()};
  if(byId('pipe-gap').value!=='')p.pipe_clearance_mm=number('pipe-gap');
  if(isManufacturerCatalogue(byId('net-fitting-catalog').value))p.fitting_catalog=byId('net-fitting-catalog').value;
  if(p.fitting_catalog==='instrumentation-316-rt/3.0')p.network_options.direct_mount_tees=byId('net-direct-tee').checked;
  if(p.routing_style==='equipment_axes_90deg')p.local_spatial_bends=byId('local-spatial').checked;
  const mounts=json('net-mounts');if(mounts.length)p.network_options.mounting_zones=mounts;
  if(byId('net-first-solution').checked)p.network_options.stop_after_first_solution=true;
  if(number('net-escape')>0)p.network_options.port_escape_mm=number('net-escape');
  const scene=json('net-scene');if(task.point_cloud){p.point_cloud=task.point_cloud;p.extra_obstacles=json('net-obstacles');}else if(scene?.id){p.scene=scene;p.extra_obstacles=json('net-obstacles');}else p.obstacles=json('net-obstacles');
  if(task.initial_tubes?.length&&p.connections.length){
   const edgeKey=edge=>JSON.stringify([...edge].sort());
   const activeEdges=new Set(p.connections.map(edgeKey));
   const hints=task.initial_tubes.filter(t=>activeEdges.has(edgeKey(t.connection)));
   if(hints.length)p.initial_tubes=structuredClone(hints);
  }
  const bounds=json('net-bounds');if(bounds.length)p.network_options.bounds=bounds;
  return window.bendDieControls.apply(p);
 }
 function mode(value,{restoreSingle=true}={}){
  if(value===active)return;window.workbenchReplace(value?'network':'single');running=false;busy=false;jobId=null;manualCase=null;byId('generate').disabled=false;byId('compare').disabled=false;byId('compare-all').disabled=false;byId('net-cancel').disabled=true;rankTicket++;clearTimeout(previewTimer);modeWeightCaches[active?'network':'single']=weightCache;workbenchSettings.enter(value?'network':'single');weightCache=modeWeightCaches[value?'network':'single'];active=value;loadTicket++;sceneTicket++;document.body.classList.toggle('network-mode',active);set('length-label',active?'连接总长':'展开长度');
  for(const option of byId('algorithm').options)if(option.dataset.networkOnly){option.hidden=!active;option.disabled=!active||option.dataset.available!=='1';}
  byId('mode-single').classList.toggle('active',!active);byId('mode-network').classList.toggle('active',active);
  byId('network-controls').hidden=!active;byId('network-results').hidden=!active;byId('net-compare-options').hidden=!active;byId('network-alternatives').hidden=!active;byId('net-placement').hidden=true;byId('single-evaluation').parentElement.hidden=active;byId('single-metrics').hidden=true;
  byId('generate').textContent=active?'生成整套管路 →':'生成候选路径 →';
  byId('compare').textContent=active?'对比勾选算法':'对比当前算法';
  byId('compare-all').hidden=active;
  document.querySelector('.candidate-bar h2').textContent=active?'全部候选':'候选方案';
  byId('compare-rows').replaceChildren();byId('compare-export').disabled=true;
  set('compare-progress','');set('execution','');byId('execution').hidden=true;byId('assembly-summary').hidden=true;
  if(!active){if(running)cancel();updateAssemblyEditor();invalidate();if(restoreSingle&&activeScene&&!activeAssembly)loadTask({...input(),name:singleTaskName}).catch(error);}else{revision++;netResult=null;netSelected=null;pipe=null;clearDisplay();if(task.ports)preview().catch(error);}
 }
 function clearDisplay(){viewBind=null;byId('net-placement').hidden=true;for(const id of ['net-metrics','net-extra-metrics','net-tubes','net-pipe','net-contributions','net-checks','net-representatives','net-search-trace'])if(byId(id))byId(id).replaceChildren();for(const id of ['net-diagnostics','net-coverage','net-reason','net-pipe-info','net-bom','net-diversity','net-profile-summary'])set(id,'');for(const id of ['length','bends','clearance-result','fitting-count','valid','error'])set(id,'—');byId('clearance-result')?.classList.remove('bad');set('timing','');set('total','套');byId('candidates').replaceChildren();byId('rows').replaceChildren();byId('checks').replaceChildren();for(const id of ['csv','json','image','net-zip','net-model'])byId(id).disabled=true;if(byId('net-zip'))byId('net-zip').textContent='导出整网 ZIP';setStatus('网络参数待生成');}
 function markPortGroups(){const rows=[...byId('net-ports').children];const counts=new Map();for(const tr of rows){const group=tr.querySelector('[data-field="identity"][data-index="1"]')?.value.trim()||'';counts.set(group,(counts.get(group)||0)+1);}for(const tr of rows){const group=tr.querySelector('[data-field="identity"][data-index="1"]');const n=counts.get(group?.value.trim()||'')||0;if(group)group.setAttribute('aria-invalid',n<2||n>8?'true':'false');}}
 function applyExportState(){const flags=window.jobView.exportsFor({superseded:!!viewBind?.superseded,ticket:viewBind?.ticket,revision,sha:viewBind?.sha||'',resultSha:netResult?.input_sha256||'',jobId:viewBind?.jobId,activeJobId:jobId,manual:viewBind?.manual||'',manualCase:manualCase||'',pipe:!!pipe});const valid=window.workbenchState.canExport()&&window.workbenchVerified(netSelected);for(const id of ['json','image','net-model'])byId(id).disabled=!valid||!flags[id==='net-model'?'model':id];byId('csv').disabled=!valid||!flags.csv;byId('net-zip').disabled=!valid||!flags.zip;byId('net-zip').textContent=netResult?.solutions?.length?'导出整网 ZIP':'导出诊断 ZIP';}
 function invalidateNetwork(){
  if(!active)return;const old={...window.workbenchState.value};if(['queued','running','cancelling'].includes(old.lifecycle))window.workbenchCancelJob(old.mode,old.jobId);window.workbenchState.invalidate('几何或求解参数已修改');setRunning(false);revision++;rankTicket++;loadTicket++;markPortGroups();
  if(viewBind&&netResult){viewBind.superseded=true;applyExportState();set('message','表单已改。画面仍是上一份方案，导出已停用。');setStatus('参数已修改，画面为上一份方案','bad');}
  else{netResult=null;netSelected=null;pipe=null;normalized=null;model=null;clearDisplay();set('net-diagnostics','参数已修改，重新规划后再判断整网。');}
  if(running)cancel(false);clearTimeout(previewTimer);previewTimer=setTimeout(()=>preview().catch(error),450);
 }
 async function preview(){if(!active)return;const ticket=++loadTicket,owner=window.workbenchState.request('scene');let p;try{p=readTask();}catch(e){if(active&&ticket===loadTicket)throw e;return;}markPortGroups();if(viewBind?.superseded)return;try{const r=await call('/api/network/preview',p);if(!active||ticket!==loadTicket||viewBind?.superseded||!window.workbenchState.accept(owner))return;normalized=r.input;model=r.model;drawNetwork();window.dispatchEvent(new CustomEvent('pointcloud-preview',{detail:r.point_cloud_diagnostics}));}catch(e){if(active&&ticket===loadTicket&&window.workbenchState.accept(owner))throw e;}}
 function resolveDefaults(p){if(p.algorithm&&p.algorithm!=='network_baseline')return p;const evaluation=p.evaluation?.profile?p.evaluation:{...baselineDefaults.evaluation,...p.evaluation};return {...p,algorithm:'network_baseline',planner_options:{...baselineDefaults.planner_options,...p.planner_options},network_options:{...baselineDefaults.network_options,...p.network_options},evaluation};}
 async function load(p,{preserveSettings=false,staged=false,accept=()=>true}={}){
  let prepared=null;
  if(staged){await examplesReady;if(!accept())return false;p=resolveDefaults(p);prepared=await call('/api/network/preview',p);if(!accept())return false;}
  mode(true);const owner=window.workbenchReplace('network');rankTicket++;running=false;busy=false;jobId=null;manualCase=null;setRunning(false);
  await examplesReady;if(!window.workbenchState.accept(owner))return false;
  p=resolveDefaults(p);
  mode(true);const kept=preserveSettings?workbenchSettings.preserved():{};if(!preserveSettings)workbenchSettings.clear();task=structuredClone(p);revision++;netResult=null;netSelected=null;pipe=null;normalized=null;model=null;
  byId('net-fitting-catalog').value=p.fitting_catalog||'illustrative-fittings/1.0';
  byId('net-direct-tee').checked=p.fitting_catalog==='instrumentation-316-rt/3.0'&&p.network_options?.direct_mount_tees!==false;
  byId('net-ports').replaceChildren();p.ports.forEach(port=>addPort({...port,connection_spec:port.connection_spec||('tube-'+(p.diameter_mm??8))}));
  byId('algorithm').value=p.algorithm||'network_baseline';byId('routing-style').value=p.routing_style||'algorithm_default';loadLocalSpatial(p);algorithmHelp();
  for(const [id,k,v] of [['diameter','diameter_mm',8],['wall','wall_mm',1],['radius','radius_mm',25],['straight','min_straight_mm',20],['clearance','clearance_mm',1],['pipe-gap','pipe_clearance_mm','']])byId(id).value=p[k]??v;
  window.bendDieControls.load(p);
  for(const [id,k,v] of [['seed','seed',7],['time-limit','time_limit_s',1],['iterations','max_iterations',6000],['grid-step','grid_step_mm',20],['attempts','attempts',2]])byId(id).value=p.planner_options?.[k]??v;
  for(const [id,k,v] of [['net-budget','time_limit_s',60],['net-layouts','max_layouts',12],['net-beam','beam_width',8],['net-step','layout_step_mm',20]])byId(id).value=p.network_options?.[k]??v;
  const mappings={'net-fitting-specs':p.fitting_specs||{},'net-locks':p.locked_fittings||[],'net-connections':p.connections||[],'net-scene':p.scene||{},'net-obstacles':p.scene||p.point_cloud?(p.extra_obstacles||[]):p.obstacles||[],'net-capsules':p.capsules||[],'net-limits':p.machine_limits||{},'net-bounds':p.network_options?.bounds||[],'net-mounts':p.network_options?.mounting_zones||[]};
  Object.entries(mappings).forEach(([id,v])=>byId(id).value=JSON.stringify(v,null,2));
  byId('net-escape').value=p.network_options?.port_escape_mm||0;
  byId('net-first-solution').checked=!!p.network_options?.stop_after_first_solution;
  byId('net-joint').checked=!!p.network_options?.joint_pose_search;
  byId('net-strategy').value=p.network_options?.layout_strategy||'baseline';
  byId('net-fitting-kinds').querySelectorAll('input').forEach(x=>x.checked=!p.network_options?.allow_kinds||p.network_options.allow_kinds.includes(x.dataset.kind));
  syncCatalogue();
  byId('net-example').value=netExamples.findIndex(x=>x.name===p.name);
  byId('net-defaults').textContent='采用本场景推荐参数';
  applyConfig(p.evaluation);workbenchSettings.restore(kept);algorithmHelp();set('net-example-help',p.description||'已导入自定义网络任务。');set('parameter-source',workbenchSettings.editedCount()?`已保留你改过的 ${workbenchSettings.editedCount()} 项`:'参数来自示例或基线');set('message',p.ports?.every(x=>x.scan_contact_mode==='installed_outlet')?'已载入现场接头中心；可按局部 +Z 方向生成管路。':isManufacturerCatalogue(p.fitting_catalog)?'已载入厂家接头；核对各设备Rc规格与旋入参考值后生成。':'当前任务使用原示意接头规格；可主动切换厂家目录。');clearDisplay();notify();window.dispatchEvent(new CustomEvent('network-task-loaded',{detail:{ports:p.ports,point_cloud:p.point_cloud}}));if(prepared){normalized=prepared.input;model=prepared.model;drawNetwork();window.dispatchEvent(new CustomEvent('pointcloud-preview',{detail:prepared.point_cloud_diagnostics}));}else await preview();return window.workbenchState.accept(owner);
 }
 function drawNetwork(){
  notify();if(!active||!window.sceneViewer||manualEditing||window.comparisonWorkbench?.active())return;
  let p=normalized;try{p=p||readTask();}catch{return;}
  const ports=p.ports||[];if(!ports.length)return;
  let currentModel=netSelected?.model||model||{parts:[],ports,geometry_sha256:JSON.stringify(ports)};
  const partial=netResult?.partial;
  if(partial&&!netSelected)currentModel={...currentModel,parts:[...(currentModel.parts||[]),...partial.fittings.flatMap(f=>f.parts)],geometry_sha256:currentModel.geometry_sha256+'partial'};
  const tubes=netSelected?.tubes||partial?.tubes||[];
  const allPoints=(netResult?.solutions||[]).flatMap(s=>s.tubes.flatMap(t=>t.vertices));
  const network_extent=allPoints.length?allPoints.reduce((b,v)=>b.map((row,i)=>row.map((x,k)=>i?Math.max(x,v[k]):Math.min(x,v[k]))),[[Infinity,Infinity,Infinity],[-Infinity,-Infinity,-Infinity]]):[];
  window.sceneViewer.update({...p,extra_obstacles:[],start:ports[0].position,end:ports.at(-1).position,network_ports:ports,obstacles:currentModel.obstacles||p.obstacles||[]},
   {id:netSelected?.id||'preview',tubes,selectedTube:pipe?.id,network_extent,
    placement_changes:byId('net-overlay').checked?fittingChanges().filter(x=>x.before&&x.after&&(x.distance>1e-6||x.rotated)):[]},currentModel);
 }
 function fittingChanges(){
  const initial=netResult?.initial_solution;if(!initial||!netSelected)return [];
  const before=new Map(initial.fittings.filter(f=>f.kind!=='plug').map(f=>[f.id,f])),after=new Map(netSelected.fittings.filter(f=>f.kind!=='plug').map(f=>[f.id,f]));
  return [...new Set([...before.keys(),...after.keys()])].sort().map(id=>{const a=before.get(id),b=after.get(id),same=a&&b&&a.kind===b.kind&&a.group===b.group,delta=same?b.center.map((v,k)=>v-a.center[k]):null;return {id,before:a,after:b,delta,distance:delta?Math.hypot(...delta):null,rotated:same&&a.orientation!==b.orientation};});
 }
 function showPlacement(){
  const a=netResult?.initial_solution,b=netSelected;byId('net-placement').hidden=!a||!b;if(!a||!b)return;
  const manual=!!netResult.manual_edit;byId('net-show-initial').textContent=manual?'手动调整前':'初始完整解';byId('net-show-best').textContent=manual?'手动调整后':'当前偏好推荐';
  byId('net-placement').querySelector('.help').textContent=manual?'比较你最初选中的方案与当前手动调整结果；原方案与修改记录分别保存。':'青色线框为原位置，红箭头为移动方向。基准是本次首个完整网络；评分包含接法、接头和管路共同变化，不是同预算算法对照。';
  const changes=fittingChanges(),moved=changes.filter(x=>x.distance>1e-6).length,rotated=changes.filter(x=>x.rotated).length,added=changes.filter(x=>!x.before).length,removed=changes.filter(x=>!x.after).length,replaced=changes.filter(x=>x.before&&x.after&&!x.delta).length;
  const gain=100*(a.evaluation.score-b.evaluation.score)/Math.max(a.evaluation.score,1e-9),delta=connectionLength(b.metrics)-connectionLength(a.metrics),bends=b.metrics.bend_count-a.metrics.bend_count;
  const structure=added||removed||replaced?'接头结构调整：新增 '+added+'、移除 '+removed+'、更换类型 '+replaced+'。':'';
  set('net-placement-summary',(b.id===a.id?(manual?'正在查看手动调整前方案。':'正在查看初始完整解。'):moved?'移动 '+moved+' 个同类接头。':structure?'同编号同类型接头没有平移。':'当前方案没有接头位置移动。')+structure+(rotated?'改变 '+rotated+' 个姿态。':'')+'连接总长 '+format(connectionLength(a.metrics),1)+' → '+format(connectionLength(b.metrics),1)+' mm（'+(delta>0?'+':'')+format(delta,1)+'）；弯数 '+a.metrics.bend_count+' → '+b.metrics.bend_count+'；评分 '+format(a.evaluation.score,4)+' → '+format(b.evaluation.score,4)+'（'+(gain>=0?'改善 ':'增加 ')+format(Math.abs(gain),2)+'%）。'+(!manual&&netResult.termination==='first_solution'?'已按“首解停止”结束，尚未继续优化。':''));
  byId('net-placement-rows').replaceChildren();for(const x of changes){const f=x.after||x.before;byId('net-placement-rows').append(cellRow([x.id+' · '+(f.locked?'锁定':!x.before?'新增':!x.after?'移除':x.delta?'可调整':'更换类型'),x.before?.center.map(v=>format(v,1)).join(', ')||'—',x.after?.center.map(v=>format(v,1)).join(', ')||'—',x.delta?.map(v=>(v>0?'+':'')+format(v,1)).join(' / ')||'—',format(x.distance,1),(x.before?.orientation??'—')+' → '+(x.after?.orientation??'—')]));}
  byId('net-show-initial').classList.toggle('active',b.id===a.id);byId('net-show-best').classList.toggle('active',b.id===netResult.solutions[0]?.id);
 }
 function setRunning(value){running=value;busy=value;byId('generate').disabled=value;byId('compare').disabled=value;byId('net-cancel').disabled=!value;if(value)byId('net-cancel').textContent='取消计算 / 对比';byId('mode-single').disabled=false;byId('mode-network').disabled=false;notify();}
 async function run(p,owner=window.workbenchState.begin(p,'network')){
  const ticket=revision,j=await call('/api/network/jobs',p),startedId=j.id;
  if(!window.workbenchState.bindJob(owner,startedId)){window.workbenchCancelJob('network',startedId);return null;}
  jobId=startedId;let previewVersion=0;
  if(stopCompare)await call('/api/network/jobs/'+startedId+'/cancel',{});
  for(;;){const status=await call('/api/network/jobs/'+startedId+'/status');
   if(!window.workbenchState.accept(owner)||jobId!==startedId){window.workbenchCancelJob('network',startedId);return null;}
   window.workbenchState.progress(owner,status);const q=status.progress||{};
   set('timing',((status.elapsed_ms??q.elapsed_ms??0)/1000).toFixed(1)+' s');
   if(['completed','cancelled','failed','interrupted'].includes(status.state)){
    if(status.error)throw Error(status.error);
    if(!status.result_available){window.workbenchState.finish(owner,{state:status.state,empty:true});return null;}
    const result=await call('/api/network/jobs/'+startedId+'/result');if(!window.workbenchState.accept(owner)||jobId!==startedId)return null;
    if(status.persistence_error)result.storage_warning=status.persistence_error;
    return {result,ticket,jobId:startedId,superseded:false};
   }
   if(status.preview_version>previewVersion&&!netSelected){const preview=await call('/api/network/jobs/'+startedId+'/preview');
    if(!window.workbenchState.accept(owner)||jobId!==startedId)return null;previewVersion=preview.preview_version;
    if(preview.preview){netSelected=preview.preview;model=preview.preview.model;drawNetwork();setStatus('计算中预览 · 已找到完整方案');}}
   byId('net-cancel').textContent=q.valid_networks?'保留已找到方案并结束':'取消计算';
   set('message',window.workbenchState.value.lifecycle==='cancelling'?'已请求取消，等待任务停止':status.state==='running'?'布局 '+(q.layout||0)+' / '+(q.layout_count||p.network_options.max_layouts)+' · 管段 '+(q.tube||0)+' / '+(q.tube_count||'—')+' · 完整候选 '+(q.valid_networks||0)+(q.connection?' · '+q.connection.join(' → '):''):'等待计算');
   await new Promise(resolve=>setTimeout(resolve,450));
  }
 }
 async function generateNetwork(){
  if(running)return;let owner;
  try{const p=readTask();owner=window.workbenchState.begin(p,'network');stopCompare=false;rankTicket++;netResult=null;netSelected=null;pipe=null;clearDisplay();setRunning(true);setStatus('正在规划网络…');drawNetwork();const outcome=await run(p,owner);if(outcome&&window.workbenchState.accept(owner))show(outcome.result,outcome);}
  catch(e){if(!owner||window.workbenchState.accept(owner)){error(e);if(owner)window.workbenchState.fail(owner,e.message);setStatus('输入或计算失败','bad');}}
  finally{if(!owner||window.workbenchState.accept(owner))setRunning(false);}
 }
 async function cancel(fromUser=true){stopCompare=true;const owner=window.workbenchState.capture(),id=jobId;if(id&&running){if(fromUser){window.workbenchState.cancelRequested();byId('net-cancel').disabled=true;set('message','正在取消，等待计算停止；完整候选会保留。');}try{await call('/api/network/jobs/'+id+'/cancel',{});}catch(e){if(window.workbenchState.accept(owner))error(e);}}}
 function cellRow(values,button){
  const tr=document.createElement('tr');values.forEach(v=>{const td=document.createElement('td');td.textContent=v;tr.append(td);});if(button){const td=document.createElement('td');td.append(button);tr.append(td);}return tr;
 }
 function metricCards(m){
  const parts={};for(const f of netSelected?.fittings||[]){const label=f.mount?(f.kind==='union'?'设备口直通':f.kind==='tee'?'设备口直装三通':'设备口弯头'):names[f.kind]||f.kind;parts[label]=(parts[label]||0)+1;}
  const primary=[['连接总长',format(connectionLength(m))+' mm'],['管材展开长度',format(m.length_mm)+' mm'],['弯曲工步',m.bend_count],['最小间隙',m.min_clearance_mm==null?'未验证':format(m.min_clearance_mm)+' mm']];
  const items=[['接头段长度',format(m.fitting_length_mm)+' mm'],['独立管件',m.tube_count],['接头总数 / 密封点',m.fitting_count+' / '+m.connection_count],
   ['布管接头',m.routing_fitting_count??m.fitting_count],['气口90°弯头',m.port_elbow_count||0],['气口直装三通',m.port_tee_count||0],
   ['大弯 C',m.large_c_count+' 次 / 超出 '+format(m.large_c_excess_deg,1)+'°'],['大转管 B',m.large_b_count+' 次 / 超出 '+format(m.large_b_excess_deg,1)+'°'],
   ['总弯角 C',m.total_c_deg==null?'无历史数据':format(m.total_c_deg,1)+'°'],['最大 C / 后续 B',format(m.max_c_deg,1)+'° / '+format(m.max_b_deg,1)+'°'],['累计后续 B',format(m.total_b_deg,1)+'°'],
   ['尖角（内夹角 < 90°）',m.sharp_bend_count==null?'重排后计算':m.sharp_bend_count+' 处'],['最小内夹角',m.min_corner_angle_deg==null?'—':format(m.min_corner_angle_deg,1)+'°'],['尖角附加负担',m.sharp_bend_burden==null?'重排后计算':format(m.sharp_bend_burden,2)+' 次等效弯曲'],
   ['最小外壁间隙',format(m.min_clearance_mm)+' mm'],['最短直段余量',format(m.straight_margin_mm)+' mm'],['最大外凸',m.compactness_available?format(m.max_protrusion_mm)+' mm':'无设备基准'],['平均离设备距离',m.compactness_available?format(m.mean_standoff_mm)+' mm':'—'],['接头离设备距离',m.compactness_available?format(m.fitting_standoff_mm||0)+' mm':'—'],['斜直段长度',format(m.off_axis_length_mm||0)+' mm'],['非90°弯',m.non_orthogonal_bend_count||0],['接头组成',Object.entries(parts).map(([k,v])=>k+' ×'+v).join(' / ')||'无新增接头']];
  if(netResult?.input?.pipe_clearance_mm!=null){
   for(const [label,key] of [['管壁至设备','min_equipment_clearance_mm'],['管与管外壁','min_pipe_clearance_mm']]){
    const gaps=(netSelected?.tubes||[]).map(t=>t.metrics?.[key]).filter(v=>v!=null);
    items.push([label,gaps.length?format(Math.min(...gaps))+' mm':'无对应障碍']);
   }
  }
  const fill=(host,rows)=>{host.replaceChildren();rows.forEach(([label,value])=>{const div=document.createElement('div'),small=document.createElement('span'),b=document.createElement('b');small.textContent=label;b.textContent=value;div.append(small,b);host.append(div);});};
  fill(byId('net-metrics'),primary);fill(byId('net-extra-metrics'),items);
 }
 function layoutLabel(s){
  const planes=[...new Set(s.fittings.filter(f=>['tee','cross'].includes(f.kind)).map(f=>{const axes=new Set(f.ports.flatMap(p=>p.axis.flatMap((x,i)=>Math.abs(x)>.5?[i]:[])));return axes.has(0)&&axes.has(2)?'XZ正面':axes.has(1)&&axes.has(2)?'YZ侧面':'XY水平';}))].join('/');
  const summary=(s.layout_summary||[]).filter(x=>x.family!=='direct');
  if(summary.length)return summary.map(x=>x.family.split(' + ').map(k=>k==='port elbow'?'设备口弯头':names[k]||k).join(' + ')+' · '+x.zone).join('；')+(planes?' · '+planes:'');
  return s.fittings.filter(f=>f.kind!=='plug').map(f=>names[f.kind]).join(' + ')||'独立直连支路';
 }
 function drawRepresentatives(r){
  const host=byId('net-representatives');host.replaceChildren();if(!r.solutions.length)return;
  const chosen=[],badges=new Map(),add=(s,badge)=>{if(!chosen.includes(s))chosen.push(s);if(badge){const labels=badges.get(s.id)||[];if(!labels.includes(badge))labels.push(badge);badges.set(s.id,labels);}};
  add(r.solutions[0],'当前偏好推荐');
  const families=new Map();for(const s of r.solutions)if(!families.has(layoutLabel(s)))families.set(layoutLabel(s),s);
  for(const s of families.values())add(s);
  for(const [key,label] of [['connection_length_mm','连接最短'],['bend_count','弯数最少'],['fitting_count','实物接头最少'],['max_protrusion_mm','外凸最小']]){
   const value=s=>key==='fitting_count'?fittingCount(s.metrics):key==='connection_length_mm'?connectionLength(s.metrics):s.metrics[key];
   const best=r.solutions.reduce((a,b)=>value(a)<=value(b)?a:b);
   const similar=chosen.find(s=>s!==best&&layoutLabel(s)===layoutLabel(best)&&s.metrics.bend_count===best.metrics.bend_count&&Math.abs(connectionLength(s.metrics)-connectionLength(best.metrics))/Math.max(1,connectionLength(best.metrics))<.02);
   if(chosen.includes(best)||!similar)add(best,label);
  }
  const shown=chosen.slice(0,8),points=r.solutions.flatMap(s=>s.tubes.flatMap(t=>t.vertices));
  for(const part of r.base_model?.parts||[])if(part.center&&part.center[2]>130){points.push(part.center.map((v,k)=>v-(part.size?.[k]||0)/2));points.push(part.center.map((v,k)=>v+(part.size?.[k]||0)/2));}
  const projection=p=>[.85*p[0]+.53*p[1],p[2]-.24*p[1]];
  const [low,high]=points.map(projection).reduce((bounds,p)=>bounds.map((row,i)=>row.map((x,k)=>i?Math.max(x,p[k]):Math.min(x,p[k]))),[[Infinity,Infinity],[-Infinity,-Infinity]]);
  const scale=Math.min(224/Math.max(1,high[0]-low[0]),146/Math.max(1,high[1]-low[1]));
  const project=p=>{const q=projection(p);return [120+(q[0]-(high[0]+low[0])/2)*scale,82-(q[1]-(high[1]+low[1])/2)*scale];};
  const colors=['#e48b22','#2589cd','#aa66cf','#24a68e'],groups=Object.keys(r.input.groups||{});
  const svgNode=(name,attrs)=>{const el=document.createElementNS('http://www.w3.org/2000/svg',name);Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,v));return el;};
  set('net-diversity',families.size+' 类结构 / 安装区 · '+shown.length+' 套代表');
  for(const s of shown){
   const card=document.createElement('button');card.className='net-plan-card';card.dataset.solution=s.id;card.onclick=()=>select(r.solutions.indexOf(s));
   const svg=svgNode('svg',{viewBox:'0 0 240 164','aria-hidden':'true'});
   for(const part of r.base_model?.parts||[]){
    if(part.shape==='box'&&part.center[2]>130){const corners=Array.from({length:8},(_,i)=>project(part.center.map((v,k)=>v+(i&(1<<k)?1:-1)*part.size[k]/2))),lo=[0,1].map(k=>Math.min(...corners.map(q=>q[k]))),hi=[0,1].map(k=>Math.max(...corners.map(q=>q[k])));svg.append(svgNode('rect',{x:lo[0],y:lo[1],width:hi[0]-lo[0],height:hi[1]-lo[1],fill:part.color||'#a2adb6',opacity:.2}));}
    else if(part.shape==='cylinder'&&part.a[2]>140&&part.category!=='detail'){const a=project(part.a),b=project(part.b);svg.append(svgNode('line',{x1:a[0],y1:a[1],x2:b[0],y2:b[1],stroke:part.color,'stroke-width':Math.max(2,part.radius*2*scale),opacity:.22}));}
   }
   for(const t of s.tubes){const samples=t.points.filter((_,i)=>i%3===0).concat([t.points.at(-1)]);svg.append(svgNode('polyline',{points:samples.map(p=>project(p).join(',')).join(' '),fill:'none',stroke:colors[groups.indexOf(t.group)%colors.length]||colors[0],'stroke-width':2,'stroke-linejoin':'round'}));}
   for(const f of s.fittings)if(f.center){const p=project(f.center);svg.append(svgNode('circle',{cx:p[0],cy:p[1],r:3.5,fill:'#a47726',stroke:'#fff','stroke-width':1}));}
   for(const port of r.input.ports){const p=project(port.position);svg.append(svgNode('circle',{cx:p[0],cy:p[1],r:2,fill:'#2b5269'}));}
   const title=document.createElement('b');title.textContent=s.id+' · '+layoutLabel(s);
   const badge=document.createElement('span');badge.className='net-plan-badge';badge.textContent=(badges.get(s.id)||['不同接法 / 位置']).join(' · ');
   const metrics=document.createElement('span');metrics.textContent=format(connectionLength(s.metrics),0)+' mm · '+s.metrics.bend_count+' 弯 · '+fittingText(s.metrics);
   const diff=document.createElement('small'),base=r.solutions[0].metrics,signed=(v,n=0)=>(v>0?'+':'')+format(v,n);
   diff.textContent=s===r.solutions[0]?'当前偏好的比较基准':'相比推荐：'+signed(connectionLength(s.metrics)-connectionLength(base),0)+' mm / '+signed(s.metrics.bend_count-base.bend_count)+' 弯 / '+signed(fittingCount(s.metrics)-fittingCount(base))+' 实物接头';
   card.append(svg,badge,title,metrics,diff);host.append(card);
  }
 }
 function show(r,bind={}){bind={...bind,superseded:!!bind.superseded||(bind.ticket!=null&&bind.ticket!==revision)};const keepId=netResult?.input_sha256===r.input_sha256?netSelected?.id:null;manualCase=r.manual_edit?.case_id||null;clearDisplay();window.workbenchState.finish(window.workbenchState.capture(),{superseded:bind.superseded,verified:window.workbenchVerified(r.solutions?.[0]),sha:r.input_sha256,state:r.termination==='cancelled'?'cancelled':'completed',empty:!r.solutions?.length});
  netResult=r;normalized=r.input;model=r.base_model;netSelected=null;pipe=null;
  viewBind={sha:r.input_sha256||'',ticket:bind.ticket??revision,jobId:bind.jobId===undefined?jobId:bind.jobId,manual:manualCase||'',superseded:!!bind.superseded};
  set('timing',format(r.elapsed_ms/1000)+' s');set('valid',r.solutions.length);set('total','/ '+r.solution_count+' 套');
  const term={finished:'搜索完成',layout_budgets_exhausted:'候选布局的分配预算已用尽',first_solution:'已找到首个完整网络',budget_exhausted:'预算耗尽',cancelled:'已取消',no_layout:'无可用布局'}[r.termination]||r.termination;
  const versions=r.execution?.source_versions||{};
  setStatus(viewBind.superseded?'显示修改前的方案':(r.solutions.length?(window.workbenchState.canExport()?'整网几何检查通过':'待验证，检查记录不完整'):'整网未完成'),r.solutions.length&&!viewBind.superseded?'':'bad');
  set('message',viewBind.superseded?('这是修改输入之前的方案。输入指纹 '+(viewBind.sha?viewBind.sha.slice(0,12):'无')+'。导出已停用，重新生成后才会使用当前表单。'):(r.storage_warning||term+' · '+(r.solutions.length?'只保留完整通过检查的网络；可切换偏好。':'没有完整通过检查的网络；已成功支路仅供诊断。')));
  set('execution','网络请求算法：'+(r.execution?.algorithm||'—')+' · '+(r.execution?.layout_strategy==='feedback'?'管路反馈优化':'原有布局枚举')+' · NetworkX '+(versions.networkx||'—')+' · 种子 '+(r.execution?.seed??'—')+' · machine_ready=false');byId('execution').hidden=false;
  const blockedOutlets=new Map();
  for(const attempt of r.execution?.attempts||[])for(const failure of attempt.failed_connections||[]){
   if(failure.code==='OUTLET_LEAD_COLLISION')for(const o of failure.outlets||[])blockedOutlets.set(o.device_port,o.label+'（'+o.straight_mm+' mm）');
  }
  set('net-diagnostics','终止原因：'+term+'。未通过尝试：'+(Object.entries(r.failures).map(([k,v])=>({OUTLET_LEAD_COLLISION:'已装接头沿 +Z 的必需直段与点云相交',INCLINED_PORT_REQUIRES_LOCAL_TRANSITION:'倾斜气口需开启局部空间转接',NO_AXIS_PORT_TRANSITION:'未找到满足约束的气口轴向过渡'}[k]||k)+' ×'+v).join('；')||'无')+(blockedOutlets.size?'。受阻接头：'+[...blockedOutlets.values()].join('、'):'')+(r.partial?'。未完成连接：'+r.partial.missing_connections.map(e=>e.join(' ↔ ')).join('；'):'')+((r.unconnected_ports||[]).length?'。未接通设备口：'+r.unconnected_ports.join('、'):''));
  byId('candidates').replaceChildren();r.solutions.forEach((s,i)=>{const b=document.createElement('button');b.textContent=s.id+' · '+format(connectionLength(s.metrics),1)+' mm · '+s.metrics.bend_count+'弯 · '+fittingText(s.metrics)+(s.pareto?' · 非支配':'');b.onclick=()=>select(i);byId('candidates').append(b);});
  drawRepresentatives(r);
  showSearch(r);
  const cov=r.search_coverage;set('net-coverage',cov?'有限搜索记录 · 未证明全局或局部最优。已试 '+cov.attempted_layouts+' 套布局 / '+cov.distinct_positions+' 个位置 / '+cov.distinct_kind_poses+' 种类型与姿态组合；含弯头 '+cov.elbow_layouts_tried+' 套，整网通过 '+cov.elbow_layouts_complete+' 套。区域（尝试 / 整网通过）：'+cov.regions.map(z=>z.group+' '+z.zone+' '+z.tried+' / '+z.complete).join('；')+'。设备口弯头（尝试 / 通过）：'+(cov.port_elbows||[]).map(x=>x.device_port+' '+x.tried+' / '+x.complete).join('；')+'。有限候选计数不等于空间覆盖率。':'旧结果没有区域覆盖记录。');
  if(r.solutions.length)select(Math.max(0,r.solutions.findIndex(c=>c.id===keepId)));else{byId('net-metrics').replaceChildren();byId('net-extra-metrics')?.replaceChildren();byId('net-tubes').replaceChildren();byId('net-pipe').replaceChildren();set('net-bom','');byId('net-checks').replaceChildren();set('clearance-result','—');set('fitting-count','—');drawNetwork();}
  applyExportState();
 }
 function showSearch(r){
  const teeChecks=r.execution?.direct_mount_tee_checks||[];
  if(teeChecks.length){const ports=[...new Set(teeChecks.map(x=>x.device_port))],accepted=new Set(teeChecks.filter(x=>x.installation_valid).map(x=>x.device_port));byId('net-diagnostics').textContent+='。直装三通：检查 '+ports.join('、')+'，'+(accepted.size?'其中 '+[...accepted].join('、')+' 通过安装检查，完整管路仍按原条件验证':'均未通过当前安装条件；未更改孔口、旋入值或间隙要求');}
  const ex=r.execution,stats=ex.profile?.stages||{},counts=ex.profile?.counters||{};
  const labels={layout_generation:'初始布局',layout_neighbourhood:'布局调整',socket_assignment:'孔位匹配',native_process:'原生进程',graph_search:'本地寻路',manufacturing_validation:'弯管检查',segment_collision:'线段碰撞',clearance_metrics:'间隙评价',axis_connector_route_edge:'轴向预检',short_initial_endpoints:'短端部',axis_port_transition:'气口轴向过渡',tube_solve:'单管主搜索',route_edge:'单管入口'};
  const times=Object.entries(labels).filter(([k])=>stats[k]).map(([k,label])=>label+' '+format(stats[k].exclusive_ms/1000)+' s');
  set('net-profile-summary','首个完整网络 '+(ex.first_complete_ms==null?'尚未找到':format(ex.first_complete_ms/1000)+' s')+' · 超时加时 '+(counts.tube_timeout_retries||0)+' 次（单管通过 '+(counts.tube_timeout_retry_successes||0)+' 次） · 后端调用 '+(counts.native_processes||0)+' 次 · 路线缓存命中 '+(counts.route_cache_hits||0)+' 次（其中明确因时间截断的成功 '+(counts.route_cache_hits_time_truncated||0)+' 次） · 重校验复用 '+(counts.tube_reuse_hits||0)+' 根次 · 线段检查 '+(counts.segment_collision_queries||0)+' 次（碰撞拒绝 '+(counts.segment_collision_rejections||0)+' 次） · 下界排除 '+(counts.search_bound_pruned_edges||0)+' 条边 · '+times.join('；'));
  const actions={seed:'初始接法',resume:'续接未完成支路',reroute:'重布阻挡管',remove_port_elbow:'移除可选气口弯头',change_port_adapter:'比较气口接法',move:'移动接头',rotate:'旋转 / 换孔',reassign:'孔位重配'},outcomes={complete:'完整',partial:'部分完成',layout_budget:'布局预算用尽',budget_exhausted:'总预算用尽',cancelled:'取消',invalid_fitting:'接头冲突',invalid_topology:'接法无效',routing:'已停止'};
  const host=byId('net-search-trace');host.replaceChildren();
  for(const a of ex.attempts||[]){
   const change=a.change,detail=(change?.rerouted_edges?' · 重布 '+change.rerouted_edges.map(e=>e.join(' ↔ ')).join('、'):change?.after?' · '+change.fitting+(change.after.center?' ['+change.after.center.join(', ')+']':' '+(names[change.before?.kind]||'')+' → '+(names[change.after.kind]||''))+' 姿态 '+change.after.orientation:'')+(a.effort_factor<1?' · 分配预算 '+Math.round(a.effort_factor*100)+'%':'');
   host.append(cellRow([a.layout+(a.parent_layout?' ← '+a.parent_layout:''),(actions[a.action]||a.action||'枚举')+detail,a.completed_pipes??'—',format(a.score,4),format((a.elapsed_ms||0)/1000),outcomes[a.outcome]||a.outcome||'完成']));
  }
 }
 function select(index){
  netSelected=index===-1?netResult.initial_solution:netResult.solutions[index];if(!netSelected)return;const s=netSelected,m=s.metrics;showPlacement();
  byId('candidates').querySelectorAll('button').forEach((b,i)=>b.classList.toggle('selected',i===index));
  byId('net-representatives').querySelectorAll('button').forEach(b=>b.classList.toggle('selected',b.dataset.solution===s.id));
  set('length',format(connectionLength(m)));set('bends',m.bend_count);set('clearance-result',m.min_clearance_mm==null?'未验证':format(m.min_clearance_mm));byId('clearance-result').classList.toggle('bad',window.workbenchGapBelowLimit(netResult.input,m,s.tubes));set('fitting-count',fittingCount(m));set('error',format(Math.max(...s.tubes.map(t=>t.roundtrip_position_error_mm)),6));metricCards(m);
  const bendEquivalent=s.evaluation.bend_cost_policy==='radius_straight_effort/1.0'&&s.evaluation.weights.length>0?(2*netResult.input.radius_mm+netResult.input.min_straight_mm)*s.evaluation.weights.bends/s.evaluation.weights.length:null;
  set('net-reason',profiles[s.evaluation.profile]+'得分 '+format(s.evaluation.score,4)+'；按输入气口 MST 长度 '+format(netResult.evaluation_reference.length_mm,1)+' mm 归一化。'+(bendEquivalent!==null?'当前权重下，1弯约相当于 '+format(bendEquivalent,1)+' mm 连接总长，尖角另计。':'')+(s.pareto?'在已找到候选中未被全面超过。':'可查看其他偏好的非支配方案。')+'连接总长包含接头剩余中心线，插入段不重复计入；下料看管材长度。仅比较当前保存的候选，未证明全局或局部最优。贴装距离采用任务保存的设备几何，安全间隙单独检查。');
  const scoreLabels=weightNames.slice();if(s.evaluation.fitting_count_policy!=='all_physical_fittings/2.0')scoreLabels[2]='布管接头（旧口径）';if(s.evaluation.angle_cost_policy!=='total_and_peak_c/2.0')scoreLabels[4]='大弯C（旧口径）';const compactLabel=s.evaluation.compactness_policy==='bounded_burden/2.0'?'贴近设备':'贴近设备（旧口径）';
  byId('net-contributions').replaceChildren();keys.concat('sharp_bends','regularity','compactness','local_detour').forEach((k,i)=>{const value=s.evaluation.contributions[k]||0;if(['regularity','compactness'].includes(k)&&!s.evaluation[k+'_weight'])return;if(k==='local_detour'&&(!s.evaluation.compactness_weight||s.evaluation.local_detour_policy!=='endpoint_equipment_excursion/1.0'))return;if(k==='sharp_bends'&&s.evaluation.sharp_bend_policy!=='per_bend_excess_square/1.0')return;const row=document.createElement('div'),label=document.createElement('span'),bar=document.createElement('i');label.textContent=(scoreLabels[i]||({sharp_bends:'尖角惩罚',regularity:'装配规整',compactness:compactLabel,local_detour:'局部外绕'}[k]))+' '+format(value,3);bar.style.width=Math.max(1,Math.min(100,100*value/Math.max(s.evaluation.score,.001)))+'%';row.append(label,bar);byId('net-contributions').append(row);});
  byId('net-tubes').replaceChildren();byId('net-pipe').replaceChildren();
  for(const t of s.tubes){const b=document.createElement('button');b.textContent=t.id;b.onclick=()=>selectPipe(t.id);const tr=cellRow(['',t.group,t.connection.join(' ↔ '),format(t.metrics.length_mm),t.bend_count,t.execution.actual_algorithm]);tr.firstChild.append(b);byId('net-tubes').append(tr);byId('net-pipe').add(new Option(t.id+' · '+t.connection.join(' ↔ '),t.id));}
  set('net-bom',s.bom.map(f=>f.id+' '+(f.part_number?f.part_number+' · ':'')+f.name+(f.equipment_thread?' · '+f.equipment_thread:'')+' ×'+f.quantity).join('；')||'无新增接头');
  window.renderCheckList(byId('net-checks'),s.checks);
  selectPipe(s.tubes[0].id);applyExportState();window.dispatchEvent(new CustomEvent('workbench-candidates-change'));
 }
 function selectPipe(id){
  pipe=netSelected?.tubes.find(t=>t.id===id);if(!pipe)return;byId('net-pipe').value=id;
  byId('rows').replaceChildren();for(const r of pipe.rows)byId('rows').append(cellRow([r.step,r.kind==='TAIL'?'末端直线':'弯曲',format(r.Y_mm,3),format(r.B_deg,3),format(r.C_deg,3),r.R_mm?format(r.R_mm,3):'—',r.bend_dir||'—']));
  const m=pipe.metrics;set('net-pipe-info',id+' · 初始定位 B '+format(m.initial_b_deg,2)+'°（不计后续负担）· 大弯 '+m.large_c_count+' · 大转管 '+m.large_b_count+' · 最短直段余量 '+format(m.straight_margin_mm)+' mm'+(m.compactness_available?' · 最大外凸 '+format(m.max_protrusion_mm)+' mm · 平均离设备 '+format(m.mean_standoff_mm)+' mm'+(m.local_detour_mm!==undefined?' · 局部外绕 '+format(m.local_detour_mm)+' mm':''):'')+' · 插入段已计入长度');
  drawNetwork();
 }
 async function rerank(){
  const owner=window.workbenchState.request('rank');try{const c=cfg();if(active){if(!netResult||(!jobId&&!manualCase)||manualEditing||viewBind?.superseded)return;const source=netResult,sentRevision=revision,sentJob=jobId,sentCase=manualCase,ticket=++rankTicket,keep=viewBind?{ticket:viewBind.ticket,jobId:viewBind.jobId,superseded:viewBind.superseded}:{};const r=await call(manualCase?'/api/fitting-edit/cases/'+manualCase+'/rerank':'/api/network/jobs/'+jobId+'/rerank',{evaluation:c,revision:netResult.manual_edit?.revision,original:netResult.manual_edit?.original});if(!window.workbenchState.accept(owner)||!window.jobView.acceptRerank(ticket,rankTicket)||!active||netResult!==source||revision!==sentRevision||jobId!==sentJob||manualCase!==sentCase)return;show(r,keep);set('eval-note','已重排保存的 '+r.solutions.length+' 套方案；没有重新搜索。');}
   else if(byId('single-evaluation').checked&&window.bendingPage?.result&&!window.bendingPage.stale){
    const page=window.bendingPage,pending=page.result;
    if(!pending.candidate_archive?.length){set('eval-note','重新生成以保存完整的多指标候选集合。');return;}
    const ticket=++rankTicket;
    const ranked=await window.bendingData.request('/api/plan/rerank',{result:page.result,evaluation:c});
    if(!window.workbenchState.accept(owner)||!window.jobView.acceptRerank(ticket,rankTicket)||active||page.stale||page.result!==pending)return;
    page.result=ranked;page.showResult(ranked);set('eval-note','已按服务器评分重排保存候选；未重新规划。');
   }
  }catch(e){if(window.workbenchState.accept(owner))error(e);}
 }
 async function compare(){
  if(running)return;let owner;
  try{const p=readTask(),selected=[...byId('net-compare-kinds').querySelectorAll('input:checked')].map(x=>x.value);if(!selected.length)throw Error('至少选择一个对比算法');
   owner=window.workbenchState.begin(p,'network');runs=[];stopCompare=false;netResult=null;netSelected=null;pipe=null;clearDisplay();drawNetwork();setRunning(true);byId('compare-rows').replaceChildren();const ticket=revision;
   for(const [i,id] of selected.entries()){
    if(stopCompare||ticket!==revision||!window.workbenchState.accept(owner))break;if(i)owner=window.workbenchState.begin(p,'network');
    set('compare-progress','正在比较 '+(i+1)+' / '+selected.length+'：'+id+'；每项整网预算 '+p.network_options.time_limit_s+' s');
    let outcome=null,problem='';try{outcome=await run({...p,algorithm:id},owner);}catch(e){problem=e.message;}
    if(ticket!==revision||!window.workbenchState.accept(owner))return;
    const row=window.jobView.comparisonRecord(outcome,problem),r=row.result,s=row.solution,runJob=row.jobId;
    runs.push({algorithm:id,input:p,result:r,error:row.error,job_id:runJob,superseded:row.superseded});
    const button=document.createElement('button');button.textContent='查看';button.disabled=!r;button.onclick=()=>{if(running||!r)return;jobId=runJob;show(r,{ticket:row.ticket??revision,jobId:runJob,superseded:row.superseded});};
    byId('compare-rows').append(cellRow([id,row.error||(s?'完整通过':r?.termination||'未完成'),r?format(r.elapsed_ms/1000):'—',s?format(connectionLength(s.metrics)):'—',s?s.metrics.bend_count:'—'],button));
    byId('compare-export').disabled=false;if(problem)window.workbenchState.fail(owner,problem);if(r)show(r,{ticket:row.ticket??revision,jobId:runJob,superseded:row.superseded});
   }
   if(!window.workbenchState.accept(owner))return;set('compare-progress',(stopCompare?'已停止，':'已完成，')+'保存 '+runs.length+' 项。相同输入和预算；实际调用见各管明细。');
  }catch(e){if(!owner||window.workbenchState.accept(owner))error(e);}finally{if(!owner||window.workbenchState.accept(owner))setRunning(false);}
 }
 async function zip(){
  if(!window.workbenchState.canExport()||manualEditing)return;
  const owner=window.workbenchState.capture(),source=netResult,id=netSelected?.id,caseId=manualCase;
  try{const r=await fetch(caseId?'/api/fitting-edit/cases/'+caseId+'/export':'/api/network/jobs/'+jobId+'/export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({solution_id:id,evaluation:cfg(),revision:source.manual_edit?.revision,original:source.manual_edit?.original})});if(!r.ok)throw Error((await r.json()).error);const data=await r.blob();if(!window.workbenchState.accept(owner)||source!==netResult||id!==netSelected?.id||manualEditing)return;save('tube_network_'+id+'.zip',data,'application/zip');}catch(e){if(window.workbenchState.accept(owner))error(e);}
 }
 function exportCsv(){if(!pipe||manualEditing||!window.workbenchState.canExport())return;const cols=['step','kind','Y_mm','B_deg','C_deg','R_mm','bend_dir'];save(pipe.id+'_YBC.csv','\ufeff'+[cols.join(','),...pipe.rows.map(r=>cols.map(k=>r[k]).join(','))].join('\r\n'),'text/csv;charset=utf-8');}
 async function snapshot(){if(!window.workbenchState.canExport()||manualEditing||!netSelected)return;const owner=window.workbenchState.capture(),id=netSelected.id;try{await window.workbenchExportImage({input:normalized,candidate:netSelected,model:netSelected.model,label:'整网 '+netSelected.id,allowed:()=>window.workbenchState.canExport()&&!manualEditing&&netSelected?.id===id});}catch(e){if(window.workbenchState.accept(owner))error(e);}}
 byId('mode-single').onclick=()=>mode(false);
 byId('mode-network').onclick=()=>{if(active)return;if(task.ports)mode(true);else examplesReady.then(()=>load(netExamples.find(p=>p.scene?.id==='network_front_clean_dual'&&p.fitting_catalog)||netExamples[0])).catch(error);};
 byId('net-example').onchange=()=>load(netExamples[+byId('net-example').value],{preserveSettings:true}).catch(error);
 byId('net-defaults').onclick=()=>{
  const style=byId('routing-style').value,entry=baselineRecommendations[task.name],chosen=entry?.by_style?.[style];
  if(style==='equipment_axes_90deg'&&byId('local-spatial').checked){set('message','局部空间转接未单独校准默认参数，已保留当前参数与走管要求。');return;}
  if(entry&&!chosen){set('message','当前走管形式没有单独校准的场景推荐，已保留当前参数。');return;}
  const settings=chosen?.settings||(task.algorithm==='network_baseline'?{algorithm:'network_baseline',...baselineDefaults}:task);
  const recommended={...task,...settings,clearance_mm:1,routing_style:style,planner_options:{...task.planner_options,...settings.planner_options},network_options:{...task.network_options,...settings.network_options}};
  if(chosen&&style==='equipment_axes_90deg')recommended.local_spatial_bends=false;
  task=structuredClone(recommended);workbenchSettings.clear();workbenchSettings.recommend(recommended);applyConfig(recommended.evaluation);const o=recommended.network_options||{};
  for(const [id,key,def] of [['net-budget','time_limit_s',60],['net-layouts','max_layouts',12],['net-beam','beam_width',8],['net-step','layout_step_mm',20],['net-strategy','layout_strategy','baseline'],['net-escape','port_escape_mm',0]])byId(id).value=o[key]??def;
  if(chosen)byId('net-bounds').value=JSON.stringify(o.bounds||[],null,2);
  byId('net-first-solution').checked=!!o.stop_after_first_solution;byId('net-joint').checked=!!o.joint_pose_search;invalidateNetwork();set('message','已主动恢复本场景的推荐算法、工艺、搜索与评价参数；气口、接头和障碍编辑保留。');
 };
 byId('net-add-port').onclick=()=>{addPort({adapter:isManufacturerCatalogue(byId('net-fitting-catalog').value)?'auto':'direct'});invalidateNetwork();};
 byId('net-add-lock').onclick=()=>{try{const list=json('net-locks');list.push({id:byId('net-lock-id').value,kind:byId('net-lock-kind').value,group:byId('net-lock-group').value,center:byId('net-lock-center').value.split(',').map(Number),orientation:+byId('net-lock-rotation').value});byId('net-locks').value=JSON.stringify(list,null,2);invalidateNetwork();}catch(e){error(e);}};
 byId('net-preview').onclick=()=>preview().catch(error);byId('net-cancel').onclick=()=>active?cancel():window.bendingPage.cancel().catch(error);byId('net-pipe').onchange=()=>selectPipe(byId('net-pipe').value);
 byId('net-show-initial').onclick=()=>select(-1);byId('net-show-best').onclick=()=>select(0);byId('net-overlay').onchange=drawNetwork;
 byId('net-zip').onclick=zip;byId('net-model').onclick=()=>window.workbenchState.canExport()&&!manualEditing&&save('network_model.json',JSON.stringify(netSelected?.model||model,null,2),'application/json');
 function syncCatalogue(){const real=isManufacturerCatalogue(byId('net-fitting-catalog').value);
  byId('net-direct-tee').disabled=byId('net-fitting-catalog').value!=='instrumentation-316-rt/3.0';
  set('net-catalog-help',real?(byId('net-fitting-catalog').value!=='swagelok-316-rt/1.0'?'STEP实体模型；组合目录支持8 mm / Rc1/4直装三通比较。':'旧VRML模型，保留原任务几何。')+'8 / 10 / 12 mm，Rc1/4 / Rc3/8 / Rc1/2 独立选配。模型用于三维显示、实体避障、插入座及连接总长计算。旋入值为安装参考。':'按原任务的示意尺寸规划；恢复旧任务不会自动更换接头。');
  for(const x of byId('net-fitting-kinds').querySelectorAll('input')){const supported=['tee','union','elbow'].includes(x.dataset.kind);x.disabled=real&&(!supported||x.dataset.kind==='union');if(real&&!supported)x.checked=false;if(real&&x.dataset.kind==='union')x.checked=true;x.parentElement.hidden=real&&!supported;}
  for(const option of byId('net-lock-kind').options)option.disabled=real&&option.value!=='tee';if(real)byId('net-lock-kind').value='tee';
  for(const el of byId('net-ports').querySelectorAll('.manufacturer-port'))el.hidden=!real||el.closest('tr')?.dataset.installed==='true';
 }
 let legacySpecs=null;
 byId('net-direct-tee').onchange=invalidateNetwork;
 byId('net-fitting-catalog').onchange=()=>{byId('net-direct-tee').checked=byId('net-fitting-catalog').value==='instrumentation-316-rt/3.0';if(isManufacturerCatalogue(byId('net-fitting-catalog').value)){legacySpecs=byId('net-fitting-specs').value;try{const old=JSON.parse(legacySpecs),safe={};for(const [kind,spec] of Object.entries(old))if(['tee','union','elbow'].includes(kind)){const entries=Object.entries(spec).filter(([key])=>['min_straight_mm','maintenance_mm'].includes(key));if(entries.length)safe[kind]=Object.fromEntries(entries);}byId('net-fitting-specs').value=JSON.stringify(safe,null,2);}catch{byId('net-fitting-specs').value='{}';}byId('net-kind-tee').checked=true;byId('net-kind-elbow').checked=true;}else if(legacySpecs!==null)byId('net-fitting-specs').value=legacySpecs;syncCatalogue();invalidateNetwork();};
 byId('diameter').addEventListener('change',()=>{if(!active||!isManufacturerCatalogue(byId('net-fitting-catalog').value))return;for(const el of byId('net-ports').querySelectorAll('[data-field=identity][data-index="2"]'))el.value='tube-'+byId('diameter').value;invalidateNetwork();});
 byId('net-strategy').addEventListener('change',invalidateNetwork);
 const rankButton=document.createElement('button');rankButton.id='eval-rerank';rankButton.textContent='重排已有候选';rankButton.onclick=rerank;evaluation.append(rankButton);byId('eval-profile').onchange=()=>{preset();set('eval-note','权重已调整；点击重排已有候选，不会重新求解。');};evaluation.querySelectorAll('input').forEach(e=>e.addEventListener('change',()=>{set('eval-note','权重已调整；点击重排已有候选，不会重新求解。');}));
 const examplesReady=Promise.all([call('/api/network/examples?include_site_cases=1'),call('/api/fittings'),call('/api/algorithms')]).then(([ex,cat,alg])=>{
  netExamples=ex;const baseline=alg.find(a=>a.id==='network_baseline');baselineDefaults=baseline.defaults;baselineRecommendations=baseline.recommendations||{};
  const categories=[['现场采集 20261119','现场采集 · 11月19日执行机构'],['厂家接头','厂家接头 · Swagelok + Hy-Lok'],['干净执行器场景','历史示意规格 · 干净实景'],['接头优化复杂场景','接头优化 · 多接头与复杂障碍'],['照片参考装配场景','装配 · 三通与端口弯头'],['复杂评测场景','评测 · 三个复杂装配场景'],['贴近照片的执行器场景','执行器贴装场景'],['','基础 · 单项功能验证']];
  const fieldGroups=new Set(ex.filter(p=>p.example_id&&p.example_category).map(p=>p.example_category));
  for(const name of fieldGroups)if(!categories.some(([key])=>key===name))categories.unshift([name,name]);
  for(const [category,label] of categories){const group=document.createElement('optgroup');group.label=label;ex.forEach((p,i)=>{if((p.example_category||'')===category)group.append(new Option(p.name,i));});byId('net-example').append(group);}
  cat.orientations.forEach((r,i)=>byId('net-lock-rotation').add(new Option(i+' · '+JSON.stringify(r),i)));
  alg.filter(a=>a.available&&a.id!=='auto'&&!a.network_only).forEach(a=>{const label=document.createElement('label');label.className='check-label';const x=document.createElement('input');x.type='checkbox';x.value=a.id;x.checked=['eit_star','astar'].includes(a.id);label.append(x,document.createTextNode(a.label));byId('net-compare-kinds').append(label);});
 }).catch(error);
 window.networkWorkbench={taskName:()=>task.name||'自定义整网任务',resultContext:()=>({input:normalized||task,result:netResult,selected:netSelected,model:netSelected?.model||model,source:{mode:'network',job_id:jobId,case_id:manualCase,input_sha256:netResult?.input_sha256,revision:netResult?.manual_edit?.revision},valid:!!viewBind&&viewBind.ticket===revision&&!viewBind.superseded&&window.workbenchState.canExport()&&window.workbenchVerified(netSelected),editing:manualEditing}),selectCandidate:id=>{if(manualEditing)return;const i=netResult?.solutions?.findIndex(s=>s.id===id)??-1;if(i>=0)select(i);},active:()=>active,mode,load,readTask,generate:generateNetwork,invalidate:invalidateNetwork,draw:drawNetwork,compare,
  discardPendingRank:()=>{rankTicket++;},
  editContext:()=>({active,editing:manualEditing,running:running||busy,ready:active&&!running&&!busy&&viewBind?.ticket===revision&&!viewBind?.superseded&&window.workbenchState.canExport()&&!!netResult?.solutions?.length&&window.workbenchVerified(netSelected),job_id:jobId,solution_id:netSelected?.id,case_id:manualCase,evaluation:cfg()}),
  editing:value=>{manualEditing=value;document.body.classList.toggle('network-editing',value);if(value){clearTimeout(previewTimer);loadTicket++;rankTicket++;}else if(netResult){const id=netSelected?.id;const keep=viewBind?{ticket:revision,jobId:viewBind.jobId,superseded:false,manual:manualCase}:{ticket:revision,jobId};show(netResult,keep);if(id===netResult.initial_solution?.id)select(-1);else{const index=netResult.solutions.findIndex(s=>s.id===id);if(index>=0)select(index);}}else drawNetwork();notify();},
  presentEdited:async(r,caseId)=>{const loaded=await load({...r.input,evaluation:r.display_evaluation||r.input.evaluation});if(!loaded)return false;manualCase=caseId;jobId=null;show(r,{ticket:revision,jobId:null,manual:caseId});},
  moveCandidate:delta=>{if(!netResult?.solutions?.length||viewBind?.superseded||manualEditing)return false;const index=netResult.solutions.indexOf(netSelected);if(index<0)return false;const next=Math.max(0,Math.min(netResult.solutions.length-1,index+delta));if(next===index)return false;select(next);return true;},
  loadScene:async id=>{await examplesReady;const example=netExamples.find(p=>p.example_id===id)||netExamples.find(p=>p.scene?.id===id&&p.fitting_catalog)||netExamples.find(p=>p.scene?.id===id);if(!example)throw Error('未找到指定的网络示例');await load(example);},
  saveTask:()=>{try{save('network_task.json',JSON.stringify(readTask(),null,2),'application/json');}catch(e){error(e);}},
  csv:exportCsv,json:()=>netResult&&window.workbenchState.canExport()&&!manualEditing&&save('network_result.json',JSON.stringify(netResult,null,2),'application/json'),image:snapshot,
  exportComparison:()=>save('network_comparison.json',JSON.stringify({schema_version:'network-comparison/1.0',runs},null,2),'application/json'),
  setSingleEvaluation:c=>{byId('single-evaluation').checked=!!c;applyConfig(c);},
  singleEvaluation:()=>byId('single-evaluation').checked?cfg():null,
  singleMetrics:c=>{const m=c.metrics;if(!m)return;byId('single-metrics').hidden=false;set('single-metrics','总 C '+(m.total_c_deg==null?'无历史数据':format(m.total_c_deg,1)+'°')+' · 最大 C '+format(m.max_c_deg,1)+'° · 大弯 C '+m.large_c_count+' 次（超出 '+format(m.large_c_excess_deg,1)+'°） · 后续大转管 B '+m.large_b_count+' 次（超出 '+format(m.large_b_excess_deg,1)+'°） · 初始 B '+format(m.initial_b_deg,1)+'° · 最小间隙 '+format(m.min_clearance_mm)+' mm · 直段余量 '+format(m.straight_margin_mm)+' mm'+(m.compactness_available?' · 最大外凸 '+format(m.max_protrusion_mm)+' mm · 平均离设备 '+format(m.mean_standoff_mm)+' mm':'')+(c.evaluation?' · 评价分 '+format(c.evaluation.score,4)+(c.evaluation.angle_cost_policy==='total_and_peak_c/2.0'?'（总C与最大C）':'（旧C口径）'):''));}
 };
 window.addEventListener('network-tube-select',e=>{if(!manualEditing)selectPipe(e.detail);});
})();
