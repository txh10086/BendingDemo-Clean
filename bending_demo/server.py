"""Local algorithm workbench; no equipment-control endpoint."""
from fitting_catalog import is_manufacturer
import argparse,os,logging
from functools import wraps
from storage_io import STORAGE_ERRORS,capacity,is_capacity_error,storage_message
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from data_transfer import pack
from planner import EXAMPLES, PROFILE, InputError, solve
from algorithms import catalog
from scenes import build_scene,scene_catalog
from fittings import catalogue
from network_examples import EXAMPLES as NETWORK_EXAMPLES,MANUFACTURER_EXAMPLES
from network_baseline import new_task_defaults
from network_jobs import JOBS,export_zip
import re
import runtime_build
from review_store import Store,Conflict,DEFAULT_ROOT
REVIEWS=Store(os.environ.get('BENDING_REVIEW_ROOT',str(DEFAULT_ROOT)))
from fitting_editor import FittingEditor,DEFAULT_ROOT as EDIT_ROOT
FITTING_EDITS=FittingEditor(os.environ.get('BENDING_FITTING_EDIT_ROOT',str(EDIT_ROOT)))

ROOT=Path(__file__).resolve().parent
def storage_guard(method):
    @wraps(method)
    def wrapped(self):
        try:return method(self)
        except STORAGE_ERRORS as ex:
            logging.exception('Local storage failure for %s',urlsplit(self.path).path)
            return self.reply(507 if is_capacity_error(ex) else 500,{'error':storage_message(ex),'code':'storage_full' if is_capacity_error(ex) else 'storage_io'})
    return wrapped

class Handler(BaseHTTPRequestHandler):
    def log_message(self,format,*args): pass
    def reply(self,status,body,kind="application/json; charset=utf-8"):
        if (200<=status<300 and isinstance(body,(dict,list))
                and parse_qs(urlsplit(self.path).query).get('compact')==['1']):
            body=pack(body)
        data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode("utf-8") if isinstance(body,(dict,list)) else body
        self.send_response(status);self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff");self.end_headers();self.wfile.write(data)
    @storage_guard
    def do_GET(self):
        path=urlsplit(self.path).path
        cloud_asset=re.fullmatch(r'/api/point-cloud/assets/([a-f0-9]{64})/(metadata.json|collision.json|display.json|source.ply)',path)
        if cloud_asset:
            from point_cloud import asset_bytes
            try:
                data=asset_bytes(cloud_asset[1],cloud_asset[2])
                return self.reply(200,data,'application/octet-stream' if cloud_asset[2].endswith('.ply') else 'application/json; charset=utf-8')
            except ValueError as ex: return self.reply(404,{'error':str(ex)})
        if path.startswith('/api/fitting-edit/'):
            try:
                FITTING_EDITS.synchronize(JOBS)
                if path=='/api/fitting-edit/cases':return self.reply(200,FITTING_EDITS.listing())
                if path=='/api/fitting-edit/export.json':return self.reply(200,FITTING_EDITS.export())
                result=re.fullmatch(r'/api/fitting-edit/cases/([a-f0-9]{24})/result',path)
                if result:return self.reply(200,FITTING_EDITS.workbench_result(result[1],original=parse_qs(urlsplit(self.path).query).get('original')==['1']))
                item=re.fullmatch(r'/api/fitting-edit/cases/([a-f0-9]{24})',path)
                if item:return self.reply(200,FITTING_EDITS.item(item[1]))
                asset=re.fullmatch(r'/api/fitting-edit/assets/([a-f0-9]{64})',path)
                if asset:
                    data=FITTING_EDITS.archive.get(asset[1])
                    if not isinstance(data,dict) or not {'positions','indices'}<=data.keys():raise KeyError('非模型资源')
                    return self.reply(200,data)
                return self.reply(404,{'error':'未找到编辑接口'})
            except (KeyError,FileNotFoundError):return self.reply(404,{'error':'编辑对象不存在'})
            except (ValueError,TypeError) as ex:return self.reply(400,{'error':str(ex)})
        if path.startswith('/api/automatic/'):
            from auto_experiment import DEFAULT as AUTO_ROOT,read
            study=parse_qs(urlsplit(self.path).query).get('study',['automatic'])[0]
            if study not in ('automatic','complex'):return self.reply(400,{'error':'未知实验批次'})
            if study=='complex':AUTO_ROOT=ROOT.parent/'benchmark_runs'/'complex_layout_20261013'
            try:
                if path=='/api/automatic/summary':
                    data=read(AUTO_ROOT/'summary.json')
                    data['pool_ready']=(AUTO_ROOT/'cost-pool.json').exists()
                    data['scene_labels']={s['scene_id']:s['scene_id']+' · '+s.get('family','') for s in read(AUTO_ROOT/'scenes.json')}
                    data['study']=study
                    data['analysis']=read(AUTO_ROOT/'analysis.json') if (AUTO_ROOT/'analysis.json').exists() else None
                    return self.reply(200,data)
                if path=='/api/automatic/pool':return self.reply(200,read(AUTO_ROOT/'cost-pool.json'))
                match=re.fullmatch(r'/api/automatic/result/([a-f0-9]{24})',path)
                if match:
                    folder=next((AUTO_ROOT/'runs'/stage/match[1] for stage in ('screen','layout','cost','default','validation') if (AUTO_ROOT/'runs'/stage/match[1]/'record.json').exists()),None)
                    if folder is None:raise FileNotFoundError()
                    result=read(folder/'result.json');solution=result['solutions'][0] if result['solutions'] else None
                    return self.reply(200,dict(input=result['input'],solution=solution,model=solution['model'] if solution else result['base_model'],record=read(folder/'record.json')))
                return self.reply(404,{'error':'未找到自动实验接口'})
            except FileNotFoundError:return self.reply(404,{'error':'该阶段尚无结果'})
        if path.startswith('/api/review/'):
            try:
                if path=='/api/review/queue':return self.reply(200,REVIEWS.queue())
                if path=='/api/review/export.csv':return self.reply(200,REVIEWS.csv_bytes(),'text/csv; charset=utf-8')
                if path=='/api/review/export.json':
                    data=REVIEWS.export()
                    return self.reply(200,{k:data[k] for k in ('queue','revisions','pair_votes','annotations')})
                if path=='/api/review/status':
                    with REVIEWS.connect() as c:
                        stages=[dict(r) for r in c.execute('SELECT stage,state,COUNT(*) count FROM runs GROUP BY stage,state')]
                    return self.reply(200,dict(stages=stages,calibration_frozen=bool(REVIEWS.gate('calibration'))))
                item=re.fullmatch(r'/api/review/items/([a-f0-9]{32})',path)
                if item:return self.reply(200,REVIEWS.item(item[1],parse_qs(urlsplit(self.path).query).get('details')==['1']))
                asset=re.fullmatch(r'/api/review/assets/([a-f0-9]{64})',path)
                if asset:
                    data=REVIEWS.get(asset[1])
                    if not isinstance(data,dict) or not {'positions','indices'}<=data.keys():raise KeyError('不是模型资源')
                    return self.reply(200,data)
                return self.reply(404,{'error':'未找到评审接口'})
            except (KeyError,FileNotFoundError):return self.reply(404,{'error':'评审对象不存在'})
            except ValueError as ex:return self.reply(400,{'error':str(ex)})
        if path=="/api/health":
            changed=runtime_build.changed_files()
            with JOBS.lock:
                active=sum(j['state'] in ('queued','running') for j in JOBS.jobs.values())
                unsaved=JOBS.unsaved_count()
            return self.reply(200,{"app":"bending-algorithm-demo",**runtime_build.identity(),
                "machine_control":False,"pid":os.getpid(),"restart_required":bool(changed),"changed_files":changed,"active_jobs":active,
                "unsaved_jobs":unsaved,"storage":capacity(ROOT)})
        if path=="/api/algorithms":
            from network_baseline import descriptor
            return self.reply(200,catalog()+[descriptor()])
        if path=="/api/examples":return self.reply(200,[new_task_defaults(p) for p in EXAMPLES])
        if path=="/api/scenes":return self.reply(200,scene_catalog())
        if path=="/api/profile":return self.reply(200,PROFILE)
        if path=="/api/fittings":return self.reply(200,catalogue())
        fitting=re.fullmatch(r'/api/fittings/(SS-(?:8|10|12)M0-(?:[12]-[468]RT|3)|CBTM8M-4R-S316)(/source\.stp|/display\.json)?',path)
        if fitting:
            from fitting_catalog import VERSION,registry,spec_for,step_bytes,display_bytes,model as fitting_model
            from fittings import instance
            version=parse_qs(urlsplit(self.path).query).get('catalogue',[VERSION])[0]
            try:
                row=next((x for x in registry(version)['models'] if x['part_number']==fitting[1]),None)
                if row is None:return self.reply(404,{'error':'接头型号不存在'})
                if fitting[2]=='/source.stp':return self.reply(200,step_bytes(fitting[1],version),'application/step')
                if fitting[2]=='/display.json':
                    mesh=parse_qs(urlsplit(self.path).query).get('mesh',['fine'])[0]
                    return self.reply(200,display_bytes(fitting[1],version,mesh=mesh))
                spec=spec_for(row['kind'],row['diameter_mm'],row.get('thread',{}).get('equipment_thread'),version=version)
                obj=instance(row['kind'],'CAD',[0,0,0],0,spec,'G1')
                return self.reply(200,dict(catalogue=version,metadata=row,fitting=obj,model=fitting_model(fitting[1],version),machine_ready=False))
            except ValueError as ex:return self.reply(400,{'error':str(ex)})
        if path=="/api/network/examples":
            examples=[new_task_defaults(p) for p in NETWORK_EXAMPLES+MANUFACTURER_EXAMPLES]
            if parse_qs(urlsplit(self.path).query).get('include_site_cases')!=['1']:
                return self.reply(200,examples)
            from point_cloud import ROOT as cloud_root
            captures=ROOT.parent/'examples'
            for file in sorted(captures.glob('site_*/cases/*/*.json')):
                try:
                    task=json.loads(file.read_text(encoding='utf-8'))
                    asset=task['point_cloud']['asset_id']
                    category=task.get('example_category')
                    if file.parents[2].name=='site_rgbd_20261119':
                        category='现场采集 20261119'
                    if not isinstance(category,str) or not category.strip():
                        continue
                    if not isinstance(asset,str) or not re.fullmatch(r'[a-f0-9]{64}',asset):
                        raise ValueError('Invalid point cloud asset id')
                except (OSError,ValueError,KeyError,TypeError):
                    logging.warning('Skipping unreadable site case %s',file.name)
                    continue
                if (cloud_root/asset/'metadata.json').is_file():
                    examples.append({**task,'example_category':category,'example_id':file.stem})
            return self.reply(200,examples)
        match=re.fullmatch(r'/api/(network|plan)/jobs/([a-f0-9]{32})(?:/(status|preview|result))?',path)
        if match:
            try:
                kind='single' if match[1]=='plan' else 'network'
                if JOBS.status(match[2]).get('kind','network')!=kind:raise KeyError(match[2])
                action=match[3]
                value=getattr(JOBS,action)(match[2]) if action else JOBS.get(match[2])
                return self.reply(200,value)
            except KeyError:return self.reply(404,{'error':'任务不存在或已过期'})
            except ValueError as ex:return self.reply(409,{'error':str(ex)})
        files={"/":"index.html","/index.html":"index.html","/app.js":"app.js","/style.css":"style.css",
               '/scene-viewer.js':'scene-viewer.js','/network.js':'network.js','/network.css':'network.css',
               '/benchmark.html':'benchmark.html','/layout-benchmark.html':'layout-benchmark.html',
               '/layout-benchmark.json':'layout-benchmark.json','/favicon.ico':'brand/liupanshan-symbol.png',
               '/reliability.html':'reliability.html','/reliability.json':'reliability.json','/reliability-results.zip':'reliability-results.zip'}
        files.update({'/assembly-review.html':'assembly-review.html','/assembly-review.json':'assembly-review.json',
                      '/assembly-results.zip':'assembly-results.zip'})
        for name in ('auxiliary-brand.js','auxiliary-brand.css','workbench-state.js','comparison-workbench.js','point-cloud-groups.js','data-transfer.js','job-view.js','workbench-layout.js','workbench-layout.css','bend-dies.js','scene-viewer-core.js','scene-view-frame.js','cad-mesh-display.js','point-cloud.js','point-cloud.css','review.html','review.css','review.js','automatic.html','automatic.css','automatic.js',
                     'fitting-edit.html','fitting-edit.js','fitting-edit.css','fitting-snap.js','fitting-workbench.js','fitting-workbench.css',
                     'fitting-catalogue.html','fitting-catalogue.js'):files['/'+name]=name
        for name in ('placement-review.html','placement-review.json','placement-results.zip','placement-real2-task.json','placement-real2-network.zip','placement-result.png'):
            files['/'+name]=name
        for name in ('three.module.js','three.core.js','OrbitControls.js','LICENSE'):
            files['/vendor/three/'+name]='vendor/three/'+name
        for name in ('liupanshan-horizontal.png','liupanshan-symbol.png','SourceHanSansCN-VF.woff2','FONT-LICENSE.txt','sources.json'):
            files['/brand/'+name]='brand/'+name
        assets={name:ROOT/'assets/actuator'/name for name in ('gta143.mesh.json','gta143.meta.json','sources.json','GTA-143x90.stp')}
        if path.startswith('/assets/actuator/'):
            name=path[len('/assets/actuator/'):]
            if name not in assets:return self.reply(404,{'error':'未找到模型资源'})
            f=assets[name];kind='application/json' if f.suffix=='.json' else 'application/step'
            return self.reply(200,f.read_bytes(),kind)
        if path not in files or not (ROOT/"web"/files[path]).is_file():return self.reply(404,{"error":"未找到资源"})
        f=ROOT/"web"/files[path]
        kind={".html":"text/html",".js":"text/javascript",".css":"text/css",
              '.png':'image/png','.woff2':'font/woff2','.json':'application/json','.zip':'application/zip'}.get(f.suffix,'text/plain')
        data=f.read_bytes()
        if f.name=='index.html':data=data.replace(b'__BUILD_ID__',runtime_build.BUILD_ID.encode())
        self.reply(200,data,kind+("; charset=utf-8" if kind.startswith('text/') or kind=='application/json' else ''))
    @storage_guard
    def do_POST(self):
        route=urlsplit(self.path).path
        if route=='/api/point-cloud/import':
            from point_cloud import import_ply,MAX_BYTES,PLY_SIZE_ERROR
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=MAX_BYTES: raise InputError(PLY_SIZE_ERROR)
                if 'application/octet-stream' not in self.headers.get('Content-Type',''): raise InputError('请上传PLY二进制文件内容')
                query=parse_qs(urlsplit(self.path).query)
                def arg(name,default):return query.get(name,[default])[0]
                payload=self.rfile.read(n)
                if len(payload)!=n: raise InputError('点云文件上传不完整')
                ref=import_ply(payload,filename=arg('filename','cloud.ply'),units=arg('units','m'),
                               voxel_mm=float(arg('voxel_mm','4')),padding_mm=float(arg('padding_mm','1')),
                               mode=arg('mode','convex_hull'))
                return self.reply(201,ref)
            except (ValueError,TypeError,KeyError,OverflowError) as ex:return self.reply(400,{'error':str(ex)})
        if route=='/api/point-cloud/rebuild':
            from point_cloud import resolve,asset_bytes,import_ply
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=120000 or 'application/json' not in self.headers.get('Content-Type',''):
                    raise InputError('请提交不超过120KB的JSON')
                raw=json.loads(self.rfile.read(n).decode('utf-8'))
                ref,_=resolve(raw['point_cloud']);meta=ref['metadata']
                return self.reply(200,import_ply(asset_bytes(ref['asset_id'],'source.ply'),filename=meta['filename'],
                    units=meta['input_units'],mode=raw.get('mode',meta['mode']),
                    voxel_mm=raw.get('voxel_mm',meta['voxel_mm']),padding_mm=raw.get('padding_mm',meta['padding_mm']),
                    outlet_refinement=raw.get('outlet_refinement',meta.get('outlet_refinement'))))
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as ex:return self.reply(400,{'error':str(ex)})
        if route=='/api/point-cloud/poses':
            from point_cloud import parse_poses
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=120000:raise InputError('气口位姿请求过大')
                raw=json.loads(self.rfile.read(n).decode('utf-8'))
                ports=parse_poses(raw.get('poses'),units=raw.get('units','m'),order=raw.get('order','wxyz'),
                                  outward=raw.get('outward','+Z'),diameter_mm=raw.get('diameter_mm',8),group=raw.get('group','G1'),
                                  position_reference=raw.get('position_reference','device_thread_mouth'),socket_contact_mm=raw.get('socket_contact_mm'),
                                  min_straight_mm=raw.get('min_straight_mm',25.))
                return self.reply(200,{'ports':ports})
            except (ValueError,TypeError,KeyError,AttributeError) as ex:return self.reply(400,{'error':str(ex)})
        if route.startswith('/api/fitting-edit/'):
            try:
                origin=self.headers.get('Origin')
                if origin and urlsplit(origin).netloc!=self.headers.get('Host'):return self.reply(403,{'error':'编辑只接受本站请求'})
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=8000000 or 'application/json' not in self.headers.get('Content-Type',''):raise ValueError('请提交不超过8MB的JSON')
                raw=json.loads(self.rfile.read(n).decode('utf-8'),parse_constant=lambda x: (_ for _ in ()).throw(ValueError('不接受非有限数值')))
                if not isinstance(raw,dict):raise ValueError('请求需为对象')
                FITTING_EDITS.synchronize(JOBS)
                if route=='/api/fitting-edit/from-job':
                    return self.reply(200,FITTING_EDITS.register_job(JOBS.get(raw['job_id']),raw.get('solution_id'),raw.get('evaluation')))
                if route=='/api/fitting-edit/complete':return self.reply(200,FITTING_EDITS.complete())
                item=re.fullmatch(r'/api/fitting-edit/cases/([a-f0-9]{24})/(draft|adapter|plan|validate|adopt|discard|note|attempt|rerank|export)',route)
                if not item:return self.reply(404,{'error':'未找到编辑接口'})
                key,action=item.groups()
                if action in ('rerank','export'):
                    from network_jobs import rerank_result
                    original=raw.get('original') is True or action=='export' and raw.get('solution_id')=='R00'
                    result=FITTING_EDITS.workbench_result(key,original=original,revision=raw.get('revision'))
                    if raw.get('evaluation') is not None:result=rerank_result(result,raw['evaluation'])
                    if action=='rerank':return self.reply(200,result)
                    return self.reply(200,export_zip(result,raw.get('solution_id')),'application/zip')
                if action=='draft':return self.reply(200,FITTING_EDITS.draft(key,raw))
                if action=='adapter':return self.reply(200,FITTING_EDITS.set_adapter(key,raw))
                if action=='adopt':return self.reply(200,FITTING_EDITS.adopt(key,raw))
                if action=='discard':return self.reply(200,FITTING_EDITS.discard(key,raw))
                if action=='note':return self.reply(200,FITTING_EDITS.note(key,raw))
                if action=='attempt':return self.reply(200,FITTING_EDITS.record_attempt(key,raw.get('expected_revision'),JOBS.get(raw['job_id'],include_request=True)))
                if action=='validate':return self.reply(200,FITTING_EDITS.validate(key,raw,JOBS.get(raw['job_id'])))
                if runtime_build.changed_files():raise Conflict('程序已更新，请重启演示服务后重新走管；草稿已保留')
                return self.reply(202,FITTING_EDITS.start_job(key,raw.get('expected_revision'),JOBS,raw.get('evaluation')))
            except Conflict as ex:return self.reply(409,{'error':str(ex)})
            except KeyError:return self.reply(404,{'error':'编辑对象或任务不存在'})
            except (ValueError,TypeError,OverflowError) as ex:return self.reply(400,{'error':str(ex)})
        if route.startswith('/api/review/'):
            try:
                origin=self.headers.get('Origin')
                if origin and urlsplit(origin).netloc!=self.headers.get('Host'):return self.reply(403,{'error':'评审修改只接受本站请求'})
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=8000000 or 'application/json' not in self.headers.get('Content-Type',''):raise ValueError('请提交不超过8MB的JSON')
                raw=json.loads(self.rfile.read(n).decode('utf-8'),parse_constant=lambda x: (_ for _ in ()).throw(ValueError('不接受非有限数值')))
                if not isinstance(raw,dict):raise ValueError('请求需为对象')
                item=re.fullmatch(r'/api/review/items/([a-f0-9]{32})',route)
                if item:return self.reply(200,REVIEWS.save(item[1],raw))
                if route=='/api/review/backup':
                    path=REVIEWS.backup();return self.reply(200,dict(saved=True,name=path.name))
                if route=='/api/review/calibration':return self.reply(200,REVIEWS.calibration(raw))
                return self.reply(404,{'error':'未找到评审接口'})
            except Conflict as ex:return self.reply(409,{'error':str(ex)})
            except KeyError:return self.reply(404,{'error':'评审对象不存在'})
            except (ValueError,TypeError) as ex:return self.reply(400,{'error':str(ex)})
        match=re.fullmatch(r'/api/network/jobs/([a-f0-9]{32})/(cancel|rerank|export)',route)
        single_cancel=re.fullmatch(r'/api/plan/jobs/([a-f0-9]{32})/cancel',route)
        if route not in ('/api/plan','/api/plan/jobs','/api/plan/rerank','/api/scene','/api/network/jobs','/api/network/preview') and not match and not single_cancel:return self.reply(404,{"error":"未找到接口"})
        if route in ('/api/plan','/api/plan/jobs','/api/plan/rerank','/api/network/jobs') and runtime_build.changed_files():
            return self.reply(409,{'error':'程序文件已更新，请重新运行 START_DEMO.cmd 后刷新页面；当前结果和参数可先导出保存。'})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=16777216:raise InputError("请求大小需在1字节至16MiB之间")
            if "application/json" not in self.headers.get("Content-Type",""):raise InputError("请提交application/json")
            raw=json.loads(self.rfile.read(n).decode("utf-8"),parse_constant=lambda x: (_ for _ in ()).throw(InputError("不接受NaN/Infinity")))
            if not isinstance(raw,dict):raise InputError('请求必须是JSON对象')
            if route=='/api/plan/jobs':return self.reply(202,JOBS.create(raw,kind='single'))
            if single_cancel:
                if JOBS.status(single_cancel[1]).get('kind')!='single':raise KeyError(single_cancel[1])
                return self.reply(200,JOBS.cancel(single_cancel[1]))
            if route=='/api/plan/rerank':
                from network_jobs import rerank_tube_result
                return self.reply(200,rerank_tube_result(raw.get('result'),raw.get('evaluation')))
            if route=='/api/network/jobs':return self.reply(202,JOBS.create(raw))
            if route=='/api/network/preview':
                from network_planner import normalize,model_for
                from fittings import locked_instance
                p,specs=normalize(raw)
                fits=[locked_instance(f,specs) for f in p['locked_fittings']]
                if is_manufacturer(p.get('fitting_catalog')) and not p['connections']:
                    from fitting_catalog import mounted
                    occupied={f['mount']['device_port'] for f in fits if f.get('mount')}
                    for port in p['ports']:
                        if port['id'] not in occupied and port.get('scan_contact_mode')!='installed_outlet':
                            fits.append(next(mounted(port,specs,'elbow' if port.get('adapter')=='required' else 'union')))
                from point_cloud import mounting_diagnostics
                return self.reply(200,{'input':p,'model':model_for(p,fits),'point_cloud_diagnostics':mounting_diagnostics(p,fits)})
            if match:
                id_,action=match.groups()
                if action=='cancel':return self.reply(200,JOBS.cancel(id_))
                if action=='rerank':return self.reply(200,JOBS.rerank(id_,raw.get('evaluation')))
                r=JOBS.rerank(id_,raw['evaluation']) if raw.get('evaluation') else JOBS.get(id_)['result']
                if r is None:raise InputError('任务尚未结束')
                return self.reply(200,export_zip(r,raw.get('solution_id')),'application/zip')
            if route=='/api/scene':
                built=build_scene(raw)
                from solid_geometry import display_model
                return self.reply(200,{'model':display_model(built['model']),'task':built['task']})
            self.reply(200,solve(raw))
        except (ValueError,TypeError,KeyError,OverflowError) as ex:self.reply(400,{"error":str(ex)})
        except STORAGE_ERRORS:raise
        except Exception:
            logging.exception('Request failed for %s',route)
            self.reply(500,{"error":"规划计算失败，请检查输入并查看本地验证记录"})

def main():
    # Load backend adapters under the same identity before accepting requests.
    import tube_astar,tube_lattice,tube_optimization,grid_planners
    ap=argparse.ArgumentParser();ap.add_argument("--port",type=int,default=8775);args=ap.parse_args()
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    print(f"Bending algorithm demo: http://127.0.0.1:{server.server_port}",flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=="__main__":main()
