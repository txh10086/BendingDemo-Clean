"""Single-reviewer, append-only research archive, independent of runtime/jobs.

No accounts or background pruning. Content hashes bind physical geometry,
display assets and protocol. SQLite transactions provide optimistic concurrency.
"""
from __future__ import annotations
import base64,copy,csv,hashlib,io,json,math,os,random,re,sqlite3,time,uuid,zipfile
from contextlib import contextmanager
from pathlib import Path
from storage_io import atomic_write

ROOT=Path(__file__).resolve().parent
DEFAULT_ROOT=ROOT.parent/'experiment_data'/'study_20261013_v1'
ADOPTIONS=('unchanged','minor','major','reject','information')
TAGS=('多余绕行','局部多弯','接头位置','接头方向','管间关系','突出过大','操作/维护','工艺余量','疑似碰撞/显示错误','其他')
DIMENSIONS=('走管简洁性','接头布置','整体规整','装配维护便利性','工艺合理性')

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def now():return time.time()
def renderer_hash():
    names=['web/scene-viewer-core.js','web/review.js','web/review.css','web/review.html',
           'web/vendor/three/three.module.js','web/vendor/three/three.core.js','web/vendor/three/OrbitControls.js']
    return digest({n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in names if (ROOT/n).exists()})

class Conflict(ValueError):pass
class GateError(ValueError):pass

class Store:
    def __init__(self,root=DEFAULT_ROOT):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        self.blobs=self.root/'objects';self.blobs.mkdir(exist_ok=True)
        self.db=self.root/'review.sqlite3'
        with self.connect() as c:
            c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS protocols(id TEXT PRIMARY KEY, body TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS scenes(id TEXT PRIMARY KEY, family TEXT NOT NULL, parent TEXT NOT NULL,
              split TEXT NOT NULL, body TEXT NOT NULL, input_hash TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, stage TEXT NOT NULL, scene TEXT NOT NULL,
              state TEXT NOT NULL, metadata TEXT NOT NULL, result_hash TEXT, error TEXT, created REAL NOT NULL, ended REAL);
            CREATE TABLE IF NOT EXISTS solutions(review_id TEXT PRIMARY KEY, geometry_id TEXT NOT NULL,
              model_hash TEXT NOT NULL, renderer_hash TEXT NOT NULL, protocol TEXT NOT NULL, body_hash TEXT NOT NULL,
              eligible INTEGER NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS run_solutions(run TEXT NOT NULL, review TEXT NOT NULL, ordinal INTEGER NOT NULL,
              recommended INTEGER NOT NULL DEFAULT 0, candidate_hash TEXT, PRIMARY KEY(run,review));
            CREATE TABLE IF NOT EXISTS queue(id TEXT PRIMARY KEY, batch TEXT NOT NULL, ordinal INTEGER NOT NULL,
              mode TEXT NOT NULL, left_id TEXT NOT NULL, right_id TEXT, repeat_of TEXT,
              active INTEGER NOT NULL DEFAULT 1, base_batch TEXT,
              UNIQUE(batch,ordinal));
            CREATE TABLE IF NOT EXISTS revisions(queue TEXT NOT NULL, revision INTEGER NOT NULL,
              request_id TEXT NOT NULL UNIQUE, action TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL,
              PRIMARY KEY(queue,revision));
            CREATE TABLE IF NOT EXISTS pair_votes(queue TEXT NOT NULL, revision INTEGER NOT NULL,
              choice TEXT NOT NULL, PRIMARY KEY(queue,revision));
            CREATE TABLE IF NOT EXISTS annotations(queue TEXT NOT NULL, revision INTEGER NOT NULL,
              ordinal INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(queue,revision,ordinal));
            CREATE TABLE IF NOT EXISTS gates(name TEXT PRIMARY KEY, body TEXT NOT NULL, created REAL NOT NULL);
            CREATE TRIGGER IF NOT EXISTS immutable_revisions_update BEFORE UPDATE ON revisions
              BEGIN SELECT RAISE(ABORT,'ratings are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_revisions_delete BEFORE DELETE ON revisions
              BEGIN SELECT RAISE(ABORT,'ratings are append-only'); END;
            ''')
            if 'candidate_hash' not in {r[1] for r in c.execute('PRAGMA table_info(run_solutions)')}:
                c.execute('ALTER TABLE run_solutions ADD COLUMN candidate_hash TEXT')
            for name,kind in (('active','INTEGER NOT NULL DEFAULT 1'),('base_batch','TEXT')):
                if name not in {r[1] for r in c.execute('PRAGMA table_info(queue)')}:c.execute('ALTER TABLE queue ADD COLUMN '+name+' '+kind)
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=30);c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=30000')
        try:
            with c:yield c
        finally:c.close()
    def put(self,value):
        data=canonical(value);key=hashlib.sha256(data).hexdigest();path=self.blobs/(key+'.json')
        if not path.exists():
            atomic_write(path,data)
        return key
    def get(self,key):
        if not re.fullmatch('[a-f0-9]{64}',key):raise ValueError('无效存档ID')
        data=(self.blobs/(key+'.json')).read_bytes()
        if hashlib.sha256(data).hexdigest()!=key:raise ValueError('存档校验不一致')
        return json.loads(data)
    def register_protocol(self,body):
        key=digest(body)
        with self.connect() as c:c.execute('INSERT OR IGNORE INTO protocols VALUES(?,?,?)',(key,canonical(body).decode(),now()))
        return key
    def register_scene(self,scene):
        key=scene['scene_id'];encoded=canonical(scene).decode()
        with self.connect() as c:
            old=c.execute('SELECT body FROM scenes WHERE id=?',(key,)).fetchone()
            if old and old['body']!=encoded:raise Conflict('场景已冻结；修改需建立新scene_id')
            c.execute('INSERT OR IGNORE INTO scenes VALUES(?,?,?,?,?,?)',
                (key,scene['family_id'],scene['parent_scene_id'],scene['split'],encoded,digest(scene['input'])))
    def begin_run(self,stage,scene,metadata):
        key=uuid.uuid4().hex
        with self.connect() as c:c.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)',
            (key,stage,scene,'running',canonical(metadata).decode(),None,None,now(),None))
        return key
    def finish_run(self,key,result=None,error=None,state='completed'):
        body=self.put(result) if result is not None else None
        with self.connect() as c:
            c.execute('UPDATE runs SET state=?,result_hash=?,error=?,ended=? WHERE id=? AND state=?',
                (state,body,error,now(),key,'running'))
    def archive(self,run,p,solution,protocol,eligible=True,diagnosis=None):
        from network_planner import model_for
        s=copy.deepcopy(solution or {});model=copy.deepcopy(s.get('model') or model_for(p,s.get('fittings',[])))
        # Retain immutable mesh bytes, never a pointer to mutable live CAD.
        for part in model.get('parts',[]):
            if part.get('shape')=='mesh':
                url=part.get('url','');prefix='/assets/actuator/'
                if url.startswith('/api/review/assets/'):
                    key=url.rsplit('/',1)[1];self.get(key)
                else:
                    if not url.startswith(prefix):raise ValueError('未支持的模型资源')
                    filename=url[len(prefix):]
                    if '/' in filename or '\\' in filename:raise ValueError('模型资源路径错误')
                    key=self.put(json.loads((ROOT/'assets'/'actuator'/filename).read_text('utf-8')))
                part['url']='/api/review/assets/'+key
        physical={k:p.get(k) for k in ('ports','obstacles','capsules','diameter_mm','wall_mm','radius_mm',
            'min_straight_mm','clearance_mm','machine_limits','fitting_catalog_sha256','routing_style')}
        if p.get('pipe_clearance_mm',p.get('clearance_mm'))!=p.get('clearance_mm'):
            physical['pipe_clearance_mm']=p['pipe_clearance_mm']
        physical.update(fittings=s.get('fittings',[]),connections=s.get('connections',[]),
            tubes=[{k:t.get(k) for k in ('id','group','connection','vertices','points','rows')} for t in s.get('tubes',[])])
        geometry=digest(physical);mh=digest(model);rh=renderer_hash()
        validation={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ('planner.py','network_planner.py','collision.py','fittings.py')}
        rid=digest([geometry,mh,rh,protocol,eligible,validation])
        body={'input':p,'solution':s,'model':model,'diagnosis':diagnosis,'machine_ready':False,'validation_basis':validation}
        bh=self.put(body)
        with self.connect() as c:
            c.execute('INSERT OR IGNORE INTO solutions VALUES(?,?,?,?,?,?,?,?)',
                (rid,geometry,mh,rh,protocol,bh,int(eligible),now()))
            ordinal=c.execute('SELECT COUNT(*) FROM run_solutions WHERE run=?',(run,)).fetchone()[0]
            c.execute('INSERT OR IGNORE INTO run_solutions(run,review,ordinal,recommended,candidate_hash) VALUES(?,?,?,0,?)',(run,rid,ordinal,bh))
        return rid
    def recommend(self,run,rid):
        with self.connect() as c:
            c.execute('UPDATE run_solutions SET recommended=0 WHERE run=?',(run,))
            c.execute('UPDATE run_solutions SET recommended=1 WHERE run=? AND review=?',(run,rid))
    def make_queue(self,batch,items,repeats=False,seed=20261013):
        rng=random.Random(seed);entries=[]
        for item in items:
            if isinstance(item,str):item=[item]
            sides=list(item)
            if len(sides) not in (1,2):raise ValueError('每项需含一个方案或一对方案')
            if len(sides)==2:rng.shuffle(sides)
            entries.append((uuid.uuid4().hex,sides,None))
        if repeats:
            # Insert repetitions only after >=20 intervening displayed objects.
            chosen=list(range(max(0,len(entries)-20)));rng.shuffle(chosen)
            for index in sorted(chosen[:round(len(entries)*.1)],reverse=True):
                original=entries[index];sides=original[1].copy();rng.shuffle(sides)
                at=rng.randint(index+21,len(entries));entries.insert(at,(uuid.uuid4().hex,sides,original[0]))
        with self.connect() as c:
            if c.execute('SELECT 1 FROM queue WHERE batch=?',(batch,)).fetchone():raise Conflict('队列已冻结')
            for i,(key,sides,rep) in enumerate(entries):
                for rid in sides:
                    if not c.execute('SELECT 1 FROM solutions WHERE review_id=?',(rid,)).fetchone():raise ValueError('方案不存在')
                if len(sides)==2:
                    a,b=(self.review_body(x)['input'] for x in sides)
                    fields=('ports','obstacles','capsules','radius_mm','diameter_mm','min_straight_mm','clearance_mm')
                    if (digest({k:a.get(k) for k in fields})!=digest({k:b.get(k) for k in fields})
                            or a.get('pipe_clearance_mm',a.get('clearance_mm'))!=b.get('pipe_clearance_mm',b.get('clearance_mm'))):raise ValueError('A/B必须来自相同场景和工艺')
                c.execute('INSERT INTO queue(id,batch,ordinal,mode,left_id,right_id,repeat_of) VALUES(?,?,?,?,?,?,?)',
                    (key,batch,i+1,'single' if len(sides)==1 else 'pair',sides[0],sides[1] if len(sides)>1 else None,rep))
        return len(entries)
    def review_body(self,rid):
        with self.connect() as c:row=c.execute('SELECT * FROM solutions WHERE review_id=?',(rid,)).fetchone()
        if not row:raise KeyError('评审对象不存在')
        return self.get(row['body_hash'])
    def latest(self,c,key):
        return c.execute('SELECT * FROM revisions WHERE queue=? ORDER BY revision DESC LIMIT 1',(key,)).fetchone()
    def queue(self,batch=None):
        rh=renderer_hash()
        with self.connect() as c:
            rows=c.execute('SELECT q.*,s.renderer_hash FROM queue q JOIN solutions s ON s.review_id=q.left_id WHERE q.active=1'+
                           (' AND COALESCE(q.base_batch,q.batch)=?' if batch else '')+' ORDER BY COALESCE(q.base_batch,q.batch),ordinal',(batch,) if batch else ()).fetchall()
            result=[]
            for row in rows:
                last=self.latest(c,row['id']);body=json.loads(last['body']) if last else {}
                stale=row['renderer_hash']!=rh
                if row['right_id']:stale|=c.execute('SELECT renderer_hash FROM solutions WHERE review_id=?',(row['right_id'],)).fetchone()[0]!=rh
                result.append(dict(id=row['id'],batch=row['base_batch'] or row['batch'],number=row['ordinal'],mode=row['mode'],
                    status='stale' if stale else 'submitted' if last and last['action']=='submit' else 'draft' if last else 'pending',
                    revision=last['revision'] if last else 0,tags=body.get('tags',[])))
        return result
    def blind_solution(self,rid,details=False):
        b=self.review_body(rid);p=b['input'];s=b['solution'];model=copy.deepcopy(b['model'])
        # Explicit allowlists; execution, filenames, cost, ranks never enter the API.
        view={k:copy.deepcopy(p[k]) for k in ('ports','obstacles','capsules','diameter_mm','wall_mm','radius_mm','min_straight_mm','clearance_mm','pipe_clearance_mm','machine_limits','routing_style') if k in p}
        ports=view.get('ports',[])
        for port in ports:port['label']=port['id']
        model={k:model[k] for k in ('parts','ports','obstacles','geometry_sha256','view_key','preferred_view') if k in model}
        for part in model['parts']:
            if part.get('category')=='fitting':part['label']=part['id']
        tubes=[{k:copy.deepcopy(t[k]) for k in ('id','group','connection','vertices','points') if k in t} for t in s.get('tubes',[])]
        fitting_ids=[f['id'] for f in s.get('fittings',[])]
        with self.connect() as c:meta=c.execute('SELECT * FROM solutions WHERE review_id=?',(rid,)).fetchone()
        from planner import axis_aligned_path
        diagnosis=None
        if not meta['eligible']:
            diagnosis='未交付完整方案或未通过当前统一几何检查'
            if any(not axis_aligned_path(t.get('vertices',[])) for t in s.get('tubes',[])):diagnosis='存在不沿设备坐标轴的直段，不符合本试验的轴向90度要求'
            if not s.get('tubes') or len(s['tubes'])!=len(s.get('connections',[])):diagnosis='未交付全部连接所需的完整管路'
        out=dict(review_id=rid,geometry_id=meta['geometry_id'],input=view,model=model,tubes=tubes,fitting_ids=fitting_ids,
            checks=s.get('checks',{}),eligible=bool(meta['eligible']),machine_ready=False,
            diagnosis=diagnosis,display_version=meta['renderer_hash'])
        if details:
            out['metrics']={k:v for k,v in s.get('metrics',{}).items() if k not in ('score',)}
            out['ybc']=[dict(id=t['id'],rows=t['rows']) for t in s.get('tubes',[])]
        return out
    def item(self,key,details=False):
        with self.connect() as c:
            q=c.execute('SELECT * FROM queue WHERE id=?',(key,)).fetchone()
            if not q:raise KeyError('队列项目不存在')
            last=self.latest(c,key)
        sides=[self.blind_solution(r,details) for r in (q['left_id'],q['right_id']) if r]
        return dict(id=key,batch=q['base_batch'] or q['batch'],number=q['ordinal'],mode=q['mode'],sides=sides,
            stale=any(s['display_version']!=renderer_hash() for s in sides),
            revision=last['revision'] if last else 0,action=last['action'] if last else None,
            rating=json.loads(last['body']) if last else {},tags=TAGS,dimensions=DIMENSIONS)
    def save(self,key,request):
        expected=request.get('expected_revision');request_id=request.get('request_id');action=request.get('action')
        if type(expected)!=int or expected<0 or not isinstance(request_id,str) or not re.fullmatch('[a-zA-Z0-9-]{16,80}',request_id):raise ValueError('缺少版本或请求ID')
        if action not in ('draft','submit','undo'):raise ValueError('未知评分操作')
        data=request.get('rating',{})
        if not isinstance(data,dict) or set(data)-{'adoption','score','tags','note','dimensions','annotations','camera','details_viewed','duration_ms','pair_choice','review_reason','screenshots'}:raise ValueError('评分字段错误')
        canonical(data)
        if any(not isinstance(data.get(k,''),str) for k in ('note','review_reason')):raise ValueError('备注需为文本')
        if not isinstance(data.get('tags',[]),list) or not isinstance(data.get('dimensions',{}),dict):raise ValueError('标签或分项格式错误')
        if len(data.get('note',''))>5000 or len(data.get('review_reason',''))>2000:raise ValueError('备注过长')
        if any(x not in TAGS for x in data.get('tags',[])):raise ValueError('问题标签错误')
        score=data.get('score');adoption=data.get('adoption')
        if score is not None and (type(score)!=int or score not in range(1,6)):raise ValueError('总体分需为1至5')
        if adoption is not None and adoption not in ADOPTIONS:raise ValueError('采用判断错误')
        for name,value in data.get('dimensions',{}).items():
            if name not in DIMENSIONS or (value is not None and (type(value)!=int or value not in range(1,6))):raise ValueError('分项评分错误')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            duplicate=c.execute('SELECT * FROM revisions WHERE request_id=?',(request_id,)).fetchone()
            if duplicate:
                if duplicate['queue']!=key or duplicate['action']!=action or duplicate['body']!=canonical(data).decode():raise Conflict('请求ID已用于其他操作')
                return dict(revision=duplicate['revision'],saved=True,action=action)
            q=c.execute('SELECT * FROM queue WHERE id=?',(key,)).fetchone()
            if not q:raise KeyError('队列项目不存在')
            last=self.latest(c,key);version=last['revision'] if last else 0
            if version!=expected:raise Conflict('另一标签页已保存新版本，请重新载入后合并；当前输入尚未覆盖')
            sides=[c.execute('SELECT * FROM solutions WHERE review_id=?',(x,)).fetchone() for x in (q['left_id'],q['right_id']) if x]
            if any(s['renderer_hash']!=renderer_hash() for s in sides):raise Conflict('显示版本已变化，需建立新的评审版本')
            if action=='submit':
                if q['mode']=='pair':
                    if data.get('pair_choice') not in ('A','B','equal','neither','uncertain'):raise ValueError('请选择A/B判断')
                else:
                    if adoption not in ADOPTIONS:raise ValueError('请选择采用判断')
                    if adoption=='information' and score is not None:raise ValueError('信息不足时不打总体分')
                    if adoption!='information' and score is None:raise ValueError('请给出总体1至5分')
                    if not sides[0]['eligible'] and (adoption!='information' or score is not None):raise ValueError('诊断样本不计人工质量分，请选信息不足并记录问题')
            if action=='undo':
                if not last:raise ValueError('尚无记录可撤销')
                data=json.loads(last['body']);data['review_reason']=request.get('rating',{}).get('review_reason','重新评审')
            if type(data.get('duration_ms',0)) not in (int,float) or not 0<=data.get('duration_ms',0)<=86400000:raise ValueError('评分时长错误')
            screenshots=data.get('screenshots',[])
            if not isinstance(screenshots,list) or len(screenshots)>2:raise ValueError('最多保存两张视图')
            for shot in screenshots:
                if not isinstance(shot,str) or len(shot)>2800000 or not shot.startswith('data:image/png;base64,'):raise ValueError('截图格式错误')
                if not base64.b64decode(shot.split(',',1)[1],validate=True).startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('截图需为PNG')
            annotations=data.get('annotations',[])
            if not isinstance(annotations,list) or len(annotations)>100:raise ValueError('标注过多')
            for a in annotations:
                if not isinstance(a,dict):raise ValueError('标注需为对象')
                side=a.get('side',0)
                if type(side)!=int or not 0<=side<len(sides):raise ValueError('标注视图错误')
                if a.get('review_id')!=sides[side]['review_id']:raise ValueError('标注未绑定当前方案')
                body=self.review_body(a['review_id']);sol=body['solution']
                ids=[t['id'] for t in sol.get('tubes',[])]+[f['id'] for f in sol.get('fittings',[])]
                if a.get('part_id') not in ids:raise ValueError('标注管件不存在')
                point=a.get('point',[])
                if len(point)!=3 or not all(type(v) in (int,float) and math.isfinite(v) for v in point):raise ValueError('标注坐标错误')
                if len(a.get('note',''))>2000:raise ValueError('局部备注过长')
            rev=version+1
            c.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?)',(key,rev,request_id,action,canonical(data).decode(),now()))
            if data.get('pair_choice'):c.execute('INSERT INTO pair_votes VALUES(?,?,?)',(key,rev,data['pair_choice']))
            for i,a in enumerate(annotations):c.execute('INSERT INTO annotations VALUES(?,?,?,?)',(key,rev,i,canonical(a).decode()))
        return dict(revision=rev,saved=True,action=action)
    def gate(self,name):
        with self.connect() as c:
            r=c.execute('SELECT body FROM gates WHERE name=?',('calibration:'+renderer_hash() if name=='calibration' else name,)).fetchone()
            if not r and name=='calibration':r=c.execute('SELECT body FROM gates WHERE name=?',(name,)).fetchone()
        value=json.loads(r['body']) if r else None
        if name=='calibration' and value and value.get('renderer_hash')!=renderer_hash():return None
        return value
    def freeze_gate(self,name,body):
        with self.connect() as c:
            old=c.execute('SELECT body FROM gates WHERE name=?',(name,)).fetchone()
            if old and old['body']!=canonical(body).decode():raise Conflict('阶段选择已经冻结')
            c.execute('INSERT OR IGNORE INTO gates VALUES(?,?,?)',(name,canonical(body).decode(),now()))
    def calibration(self,body):
        items=self.queue('calibration')
        if len(items)!=24 or any(x['status']!='submitted' for x in items):raise GateError('请先完成24项试评')
        if not isinstance(body.get('minor_change_boundary'),str) or len(body['minor_change_boundary'].strip())<8:raise GateError('请写明小改可采用的边界')
        if not body.get('interaction_confirmed'):raise GateError('请确认交互及评分含义')
        with self.connect() as c:
            snapshot=[dict(c.execute('SELECT * FROM revisions WHERE queue=? AND revision=?',(x['id'],x['revision'])).fetchone()) for x in items]
        body={**body,'rating_snapshot':self.put(snapshot),'renderer_hash':renderer_hash()}
        self.freeze_gate('calibration:'+renderer_hash(),body);return dict(frozen=True)
    def export(self):
        with self.connect() as c:
            data={name:[dict(r) for r in c.execute('SELECT * FROM '+name)] for name in
                ('protocols','scenes','runs','solutions','run_solutions','queue','revisions','pair_votes','annotations','gates')}
        return data
    def csv_bytes(self):
        data=self.export();out=io.StringIO();fields=['queue','revision','action','created','adoption','score','pair_choice','tags','note','duration_ms']
        w=csv.DictWriter(out,fields);w.writeheader()
        for r in data['revisions']:
            b=json.loads(r['body']);row={k:r.get(k,b.get(k,'')) for k in fields};row['tags']='|'.join(b.get('tags',[]))
            # Protect spreadsheet imports of user-entered text.
            for k,v in row.items():
                if isinstance(v,str) and v[:1] in ('=','+','-','@'):row[k]="'"+v
            w.writerow(row)
        return ('\ufeff'+out.getvalue()).encode('utf-8')
    def backup(self,destination=None):
        target=Path(destination) if destination else self.root/'backups'/('review-'+time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.zip')
        target.parent.mkdir(parents=True,exist_ok=True);snapshot=target.with_suffix('.sqlite3')
        with self.connect() as source:
            out=sqlite3.connect(snapshot)
            try:source.backup(out)
            finally:out.close()
        hashes={}
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
            other=[(p,p.relative_to(self.root).as_posix()) for directory in ('builds','run_receipts') for p in sorted((self.root/directory).glob('*')) if p.is_file()]
            other += [(p,p.name) for p in sorted(self.root.glob('*.json'))]
            for path,name in [(snapshot,'review.sqlite3')]+[(p,'objects/'+p.name) for p in sorted(self.blobs.glob('*.json'))]+other:
                data=path.read_bytes();z.writestr(name,data);hashes[name]=hashlib.sha256(data).hexdigest()
            for name in ('scene-viewer-core.js','review.html','review.js','review.css','vendor/three/three.core.js','vendor/three/three.module.js','vendor/three/OrbitControls.js'):
                path=ROOT/'web'/name
                if path.exists():
                    data=path.read_bytes();z.writestr('renderer/'+name,data);hashes['renderer/'+name]=hashlib.sha256(data).hexdigest()
            z.writestr('MANIFEST.json',canonical(hashes))
        snapshot.unlink();return target
    @staticmethod
    def restore(backup,destination):
        dest=Path(destination)
        if dest.exists() and any(dest.iterdir()):raise ValueError('恢复目标必须为空目录，原数据不会覆盖')
        with zipfile.ZipFile(backup) as z:
            manifest=json.loads(z.read('MANIFEST.json'))
            for name,expected in manifest.items():
                if Path(name).is_absolute() or '..' in Path(name).parts or '\\' in name or ':' in name or not (dest/name).resolve().is_relative_to(dest.resolve()):raise ValueError('备份路径错误')
                if hashlib.sha256(z.read(name)).hexdigest()!=expected:raise ValueError('备份文件校验失败')
            dest.mkdir(parents=True,exist_ok=True)
            for name in manifest:
                path=dest/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(z.read(name))
        store=Store(dest)
        with store.connect() as c:
            if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('恢复数据库完整性检查失败')
        return store
