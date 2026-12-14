/* Response ownership only. Solvers, geometry and archive revisions stay with their existing owners. */
(() => {
 const terminal=new Set(['completed','cancelled','failed','interrupted']);
 class WorkbenchState {
  constructor(onChange=()=>{}){this.onChange=onChange;this.sequence={};this.value={epoch:0,revision:0,run:0,mode:'single',jobId:null,lifecycle:'idle',validity:'none',sha:'',reason:'',elapsed:0,stage:'',view:{},cancelRequested:false};}
  emit(){this.onChange(this.value);}
  capture(){const s=this.value;return {epoch:s.epoch,revision:s.revision,run:s.run,mode:s.mode};}
  accept(t){const s=this.value;return !!t&&t.epoch===s.epoch&&t.revision===s.revision&&t.run===s.run&&t.mode===s.mode&&(!t.channel||this.sequence[t.channel]===t.sequence);}
  request(channel){this.sequence[channel]=(this.sequence[channel]||0)+1;return {...this.capture(),channel,sequence:this.sequence[channel]};}
  replace(mode=this.value.mode){Object.assign(this.value,{epoch:this.value.epoch+1,revision:this.value.revision+1,run:this.value.run+1,mode,jobId:null,lifecycle:'idle',validity:'none',sha:'',reason:'',elapsed:0,stage:'',cancelRequested:false});this.emit();return this.capture();}
  invalidate(reason='输入已修改'){const s=this.value;s.revision++;s.validity=s.sha?'stale':'none';s.reason=reason;s.lifecycle='idle';s.cancelRequested=false;this.emit();return this.capture();}
  begin(input,mode=this.value.mode){const s=this.value;Object.assign(s,{run:s.run+1,mode,jobId:null,lifecycle:'queued',validity:s.sha?'stale':'none',reason:'正在生成新方案',elapsed:0,stage:'queued',cancelRequested:false});this.emit();return this.capture();}
  bindJob(t,id){if(!this.accept(t))return false;this.value.jobId=id;this.emit();return true;}
  progress(t,status){if(!this.accept(t)||terminal.has(this.value.lifecycle))return false;const s=this.value;s.lifecycle=s.cancelRequested&&!terminal.has(status.state)?'cancelling':status.state;s.stage=status.progress?.phase||status.state;s.elapsed=status.elapsed_ms??status.progress?.elapsed_ms??s.elapsed;this.emit();return true;}
  finish(t,{verified=false,sha='',state='completed',empty=false,superseded=false}={}){if(!this.accept(t))return false;Object.assign(this.value,{lifecycle:state,validity:superseded?'stale':verified&&sha?'valid':empty?'none':'unverified',sha,reason:superseded?'历史方案与当前输入不一致':'',cancelRequested:false});this.emit();return true;}
  fail(t,message,state='failed'){if(!this.accept(t))return false;Object.assign(this.value,{lifecycle:state,validity:this.value.sha?'stale':'none',reason:message,cancelRequested:false});this.emit();return true;}
  cancelRequested(){this.value.cancelRequested=true;this.value.lifecycle='cancelling';this.emit();}
  canExport(){return this.value.validity==='valid'&&['completed','cancelled'].includes(this.value.lifecycle);}
  view(change){Object.assign(this.value.view,change);this.emit();}
 }
 window.WorkbenchState=WorkbenchState;
 window.workbenchState=new WorkbenchState(value=>window.dispatchEvent?.(new CustomEvent('workbench-state-change',{detail:value})));
 window.workbenchRequest=async function(url,body){return window.bendingData.request(url,body);};
 window.workbenchVerified=c=>{if(!c?.checks)return false;const required=c.tubes?['connectivity','circuit_isolation','port_occupancy','fitting_clearance','tube_collision','socket_straights','ybc_roundtrip']:['endpoint_tangents','radius_and_straight','finished_tube_obstacles','self_interference','axis_ranges','ybc_roundtrip'];return required.every(k=>c.checks[k]==='PASS')&&Object.values(c.checks).every(v=>v==='PASS');};
 window.workbenchCancelJob=async(mode,id)=>{if(!id)return;await window.bendingData.request('/api/'+(mode==='network'?'network':'plan')+'/jobs/'+id+'/cancel',{}).catch(()=>{});};
 window.workbenchReplace=mode=>{const {mode:oldMode,jobId,lifecycle}=window.workbenchState.value;if(['queued','running','cancelling'].includes(lifecycle))window.workbenchCancelJob(oldMode,jobId);return window.workbenchState.replace(mode);};
})();
