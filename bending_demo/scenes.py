"""Editable actuator assemblies and conservative collision envelopes, in mm.

The photo-inspired assemblies have illustrative dimensions. The Rotork mesh
retains its original scale, with a rigid placement only; its accessories and
connection locations remain illustrative. Every blocking rendered component
has an enclosing AABB. Decorative details are contained by a parent envelope;
selected connector tips are explicit permitted contact zones.
"""
from __future__ import annotations
import copy,hashlib,json,math
from pathlib import Path

ROOT=Path(__file__).resolve().parent
SCENE_VERSION='actuator-scenes/1.0'
SPECS=[
 ('compact_front','执行机构① · 正面附件绕管','蓝色紧凑执行机构；从定位器出口绕过减压器和电磁阀，连接左侧气口。','templates',False),
 ('crowded_front','执行机构② · 已装管路交错','加入已装仪表管和前部护架，观察新管如何避让已有装配。','templates',True),
 ('rear_cross','执行机构③ · 前后跨面连接','从背面的阀组连接正面气口，接口高度不同，需要绕过缸体和端盖。','templates',True),
 ('dual_cylinder','执行机构④ · 长缸与支架','参照第一张照片的长缸布局；增加拉杆、中央箱体、附件支架及仪表管。','templates',True),
 ('service_slot','执行机构⑤ · 托架间狭窄通道','加入上下托架及维护禁入区；调节附件位置和间隙，验证狭窄装配空间。','templates',True),
 ('cad_reference','执行机构⑥ · 厂家STEP参考','Rotork GTA-143原尺寸表面模型，配自建附件与阀体；气口位置为示意。','templates',False),
]
DEFAULTS={'accessory_forward_mm':0.,'accessory_lift_mm':0.,'maintenance_margin_mm':0.,'existing_tube':False}
COLORS={'blue':'#2785be','purple':'#7335a0','metal':'#a4b0bd','dark':'#334352','brass':'#bf9b55','tube':'#8397a8','white':'#e8edf0'}

def normalize_scene(value):
    if not isinstance(value,dict):raise ValueError('scene必须是对象')
    if set(value)-{'id','parameters','version'}:raise ValueError('未知scene字段')
    key=value.get('id')
    from actuator_networks import SCENE_IDS,CLEAN_SCENE_IDS
    from complex_scenes import SCENE_IDS as COMPLEX_IDS
    if key not in {x[0] for x in SPECS}|set(SCENE_IDS)|set(COMPLEX_IDS):raise ValueError('未知执行机构场景')
    if value.get('version',SCENE_VERSION)!=SCENE_VERSION:raise ValueError('执行机构场景版本不匹配')
    params=value.get('parameters',{})
    if not isinstance(params,dict) or set(params)-set(DEFAULTS):raise ValueError('未知场景参数')
    defaults={**DEFAULTS,'existing_tube':next((x[4] for x in SPECS if x[0]==key),False)}
    for k,(lo,hi) in {'accessory_forward_mm':(-20,80),'accessory_lift_mm':(-30,80),'maintenance_margin_mm':(0,35)}.items():
        n=params.get(k,defaults[k])
        if isinstance(n,bool) or not isinstance(n,(int,float)) or not math.isfinite(n) or not lo<=n<=hi:
            raise ValueError(f'{k}需为{lo}至{hi}的有限数值')
        defaults[k]=float(n)
    flag=params.get('existing_tube',defaults['existing_tube'])
    if not isinstance(flag,bool):raise ValueError('existing_tube必须为布尔值')
    defaults['existing_tube']=flag
    if key in CLEAN_SCENE_IDS and (flag or defaults['maintenance_margin_mm']>0):
        raise ValueError('干净实景不含已有管路或维护禁区；请使用原实景或复杂场景添加这些约束')
    return {'id':key,'parameters':defaults,'version':SCENE_VERSION}

def build_scene(value):
    scene=normalize_scene(value);key=scene['id'];p=scene['parameters']
    from actuator_networks import SCENE_IDS,build_model
    if key in SCENE_IDS:return build_model(scene)
    from complex_scenes import SCENE_IDS as COMPLEX_IDS,build_model as build_complex
    if key in COMPLEX_IDS:return build_complex(scene)
    title,description,algorithm=next((x[1],x[2],x[3]) for x in SPECS if x[0]==key)
    parts=[];obstacles=[];ports=[];qindex=0
    def envelope(id_,label,lo,hi,kind='solid'):
        obstacles.append({'id':id_+' · '+label,'min':[round(float(x),5) for x in lo],'max':[round(float(x),5) for x in hi]})
    def box(id_,label,center,size,color='metal',blocking=True,category='equipment'):
        lo=[c-s/2 for c,s in zip(center,size)];hi=[c+s/2 for c,s in zip(center,size)]
        parts.append({'id':id_,'label':label,'shape':'box','center':list(center),'size':list(size),
                      'color':COLORS.get(color,color),'collision':blocking,'category':category})
        if blocking:envelope(id_,label,lo,hi)
    def cyl(id_,label,a,b,r,color='metal',blocking=True,category='equipment'):
        # These model cylinders are aligned with one world axis.
        axis=max(range(3),key=lambda i:abs(b[i]-a[i]));lo=[];hi=[]
        for k in range(3):lo.append(min(a[k],b[k])-(0 if k==axis else r));hi.append(max(a[k],b[k])+(0 if k==axis else r))
        parts.append({'id':id_,'label':label,'shape':'cylinder','a':list(a),'b':list(b),'radius':r,
                      'color':COLORS.get(color,color),'collision':blocking,'category':category})
        if blocking:envelope(id_,label,lo,hi)
    def bolt_ring(prefix,axis,center,radius,shaft_radius,count,length):
        for n in range(count):
            theta=2*math.pi*n/count;pos=list(center);cross=[i for i in range(3) if i!=axis]
            pos[cross[0]]+=radius*math.cos(theta);pos[cross[1]]+=radius*math.sin(theta)
            end=pos.copy();end[axis]+=length
            cyl(prefix+str(n),'端盖紧固螺栓',pos,end,shaft_radius,'dark',False,'detail')
    # The valve below the actuator adds physically relevant mounting restrictions.
    cyl('valve-body','球阀阀体',[-110,0,-15],[110,0,-15],86)
    for sign in (-1,1):
        a,b=sorted((sign*118,sign*165))
        cyl('flange'+str(sign),'连接法兰',[a,0,-15],[b,0,-15],105)
        bolt_ring('flangebolt'+str(sign),0,[sign*166,0,-15],84,8,8,sign*10)
        # The bolt envelope is part of the flange fastening assembly.
        envelope('flange-fasteners'+str(sign),'法兰螺栓包络',[min(a,sign*178),-94,-109],[max(b,sign*178),94,79])
    cyl('valve-stem','阀杆与联接套',[0,0,60],[0,0,150],28,'dark')
    box('bracket-base','底部安装板',[0,0,85],[184,126,16])
    for x in (-74,74):box('bracket-leg'+str(x),'执行机构安装支架',[x,0,117],[18,110,54])
    box('bracket-top','上部安装板',[0,0,145],[190,135,14])
    if key=='dual_cylinder':
        box('drive-box','中央传动箱',[0,0,242],[190,166,185],'purple')
        for sign in (-1,1):
            lo,hi=sorted((sign*98,sign*365))
            cyl('long-can'+str(sign),'动力缸 / 弹簧筒',[lo,0,242],[hi,0,242],79,'purple')
            lo2,hi2=sorted((sign*364,sign*387))
            cyl('long-cap'+str(sign),'长缸端盖',[lo2,0,242],[hi2,0,242],86,'purple')
            bolt_ring('longbolt'+str(sign),0,[sign*387,0,242],67,6,8,sign*10)
            envelope('long-fasteners'+str(sign),'长缸端盖螺栓包络',[min(lo2,sign*398),-76,166],[max(hi2,sign*398),76,318])
            for y,z in [(-54,298),(54,298),(-54,186),(54,186)]:
                cyl('tie'+str(sign)+str(y)+str(z),'缸体拉杆',[lo,y,z],[hi,y,z],5,'metal',False,'detail')
        cyl('indicator-shaft','位置指示轴',[0,0,334],[0,0,375],22,'dark')
        box('indicator','限位开关盒',[0,0,389],[76,65,28],'dark')
    elif key=='cad_reference':
        metadata=json.loads((ROOT/'assets/actuator/gta143.meta.json').read_text(encoding='utf-8'))
        bounds=metadata['bounds'];c=[(bounds[i]+bounds[i+3])/2 for i in range(3)]
        # Source long axis Y -> world X by +90deg about Z; preserve mm scale.
        size=[bounds[4]-bounds[1],bounds[3]-bounds[0],bounds[5]-bounds[2]]
        center=[0,0,242]
        parts.append({'id':'rotork-gta143','label':'Rotork GTA-143 · 厂家STEP表面','shape':'mesh',
                      'url':'/assets/actuator/gta143.mesh.json','source_center':c,'center':center,'rotation_z':math.pi/2,
                      'size':size,'color':COLORS['blue'],'collision':True,'category':'manufacturer_cad'})
        envelope('rotork-gta143','厂家表面整体包络',[center[i]-size[i]/2 for i in range(3)],[center[i]+size[i]/2 for i in range(3)])
    else:
        box('actuator-body','齿轮齿条执行机构主体',[0,0,223],[308,142,144],'metal')
        for sign in (-1,1):
            lo,hi=sorted((sign*154,sign*224))
            cyl('endcap'+str(sign),'蓝色气缸端盖',[lo,0,223],[hi,0,223],75,'blue')
            bolt_ring('capbolt'+str(sign),0,[sign*224,0,223],58,5,8,sign*9)
            envelope('cap-fasteners'+str(sign),'端盖螺栓包络',[min(lo,sign*234),-66,157],[max(hi,sign*234),66,289])
        cyl('indicator-shaft','位置指示轴',[0,0,295],[0,0,327],21,'dark')
        cyl('indicator-cap','位置指示帽',[0,0,327],[0,0,341],29,'dark')
    # Accessory coordinates move together, including their selected outlet.
    dy=-p['accessory_forward_mm'];dz=p['accessory_lift_mm']
    def ac(v):return [v[0],v[1]+dy,v[2]+dz]
    box('accessory-plate','仪表附件安装背板',ac([0,-90,212]),[316,14,140])
    box('filter-head','过滤减压器阀头',ac([-115,-129,232]),[58,52,44],'brass')
    cyl('filter-bowl','过滤器杯体',ac([-115,-129,128]),ac([-115,-129,210]),23,'metal')
    cyl('regulator-knob','减压调节旋钮',ac([-115,-129,254]),ac([-115,-129,286]),19,'dark')
    cyl('filter-gauge','减压器压力表',ac([-115,-161,238]),ac([-115,-178,238]),27,'metal')
    cyl('gauge-face','表盘',ac([-115,-177.8,238]),ac([-115,-178,238]),24,'white',False,'detail')
    box('solenoid-body','电磁阀阀体',ac([-14,-132,190]),[58,56,46],'brass')
    box('solenoid-coil','电磁阀线圈',ac([4,-138,244]),[36,48,62],'dark')
    cyl('coil-cap','线圈顶部',ac([4,-138,275]),ac([4,-138,284]),14,'dark',False,'detail')
    # Contain the decorative cap with the coil's aggregate collision envelope.
    envelope('coil-top-envelope','线圈顶部包络',ac([-10,-152,275]),ac([18,-124,284]))
    box('positioner','阀门定位器',ac([103,-132,227]),[74,58,94],'metal')
    box('positioner-screen','定位器显示面板',ac([103,-163,235]),[49,8,45],'dark')
    cyl('accessory-gauge','辅助压力表',ac([64,-134,316]),ac([64,-152,316]),25,'metal')
    cyl('aux-face','辅助表盘',ac([64,-151.8,316]),ac([64,-152,316]),22,'white',False,'detail')
    cyl('gauge-stem','压力表接头',ac([64,-134,272]),ac([64,-134,292]),7,'brass')
    # These two connection stubs are allowed contact at the assembly interfaces.
    start=ac([103,-202,219]);end=[-205,-113,219]
    if key=='dual_cylinder':end=[-338,-116,242]
    if key=='cad_reference':end=[0,-146,322]
    ds=[0,-1,0];de=[0,1,0]
    if key=='rear_cross':
        box('rear-bracket','背面阀组支架',[122,99,294],[112,16,118])
        box('rear-manifold','背面控制阀组',[122,129,310],[88,54,70],'brass')
        start=[122,182,310];ds=[0,1,0]
    port_origin=[start[0],start[1]-ds[1]*35,start[2]]
    cyl('start-fitting','起始接口接头（允许接触）',port_origin,start,6,'brass',False,'connection')
    cyl('end-fitting','终止接口接头（允许接触）',end,[end[0],end[1]+36,end[2]],6,'brass',False,'connection')
    ports=[{'id':'S','label':'阀组出口 S','position':start,'direction':ds},{'id':'E','label':'执行机构气口 E','position':end,'direction':de}]
    if p['existing_tube']:
        # Smooth bent preinstalled tube; proxies enclose each monotone arc section.
        points=[[-178,-251,122],[-70,-251,122]]
        for i in range(1,10):
            t=i*math.pi/18;points.append([-70+20*math.sin(t),-251,142-20*math.cos(t)])
        points.append([-50,-251,306])
        for i in range(1,10):
            t=i*math.pi/18;points.append([-30-20*math.cos(t),-251,306+20*math.sin(t)])
        points.append([142,-251,326])
        parts.append({'id':'installed-tube','label':'已装仪表管（固定障碍）','shape':'tube','points':points,'radius':5,
                      'color':COLORS['tube'],'collision':True,'category':'existing_tube'})
        # Group arc points to limit solver overhead while remaining conservative.
        for j,(a,b) in enumerate([(0,1),(1,4),(4,7),(7,10),(10,11),(11,14),(14,17),(17,len(points)-1)]):
            chunk=points[a:b+1]
            envelope('installed-tube-'+str(j),'已装管段',[min(v[k] for v in chunk)-5.1 for k in range(3)],
                     [max(v[k] for v in chunk)+5.1 for k in range(3)])
        for x in (-178,142):box('tube-clamp'+str(x),'已装管固定座',[x,-251,124 if x<0 else 326],[20,20,20],'dark')
    if key=='crowded_front':
        box('front-guard','附件前部护架',[8,-295,220],[20,35,242],'dark')
        box('guard-foot','护架底脚',[8,-243,104],[80,136,16])
    if key=='service_slot':
        box('upper-tray','上侧走线托架',[-8,-253,309],[490,182,18],'dark')
        box('lower-tray','下侧管夹托架',[-8,-253,131],[490,182,18],'dark')
        box('tray-back','托架立柱',[-245,-229,220],[18,34,196],'dark')
    margin=p['maintenance_margin_mm']
    if margin>0:
        lo=ac([-146,-184-margin,205]);hi=ac([-84,-176,271])
        center=[(a+b)/2 for a,b in zip(lo,hi)];size=[b-a for a,b in zip(lo,hi)]
        box('maintenance-zone','压力表维护禁入区',center,size,'#c9983c',True,'keepout')
    # Known feasible construction is only for tests; never passed as a solver seed.
    # General witness via the front face; variants with other tangents have their own.
    front=min(start[1],end[1],min(o['min'][1] for o in obstacles))-120
    if key=='rear_cross':
        witness=[start,[start[0],310,start[2]],[-360,310,start[2]],[-360,front,start[2]],[-360,front,end[2]],[end[0],front,end[2]],end]
    elif abs(start[2]-end[2])<1e-6:
        witness=[start,[start[0],front,start[2]],[end[0],front,end[2]],end]
    else:
        high=max(start[2],end[2])+130
        witness=[start,[start[0],front,start[2]],[start[0],front,high],[end[0],front,high],[end[0],front,end[2]],end]
    source={'kind':'photo_inspired_parametric','dimensions':'illustrative_mm','identity':'不对应已确认的厂家型号',
            'collision':'分部件保守AABB，非三角网格精确碰撞','connection_contact':'S/E连接接头允许接触，其余实体均有包络'}
    if key=='cad_reference':
        source.update(kind='manufacturer_surface_plus_custom_accessories',manufacturer='Rotork GTA-143x90',
                      url='https://www.rotork.com/en/products/light-duty-fluid-actuators/gt/gt',
                      dimensions='厂家主体原尺寸，仅旋转和平移；附件、阀体和接口位置为示意',
                      cad_sha256=metadata['source_sha256'],cad_note='导入为507个表面，无封闭实体；使用整体保守包络')
    model={'scene':scene,'title':title,'description':description,'parts':parts,'obstacles':obstacles,'ports':ports,'source':source}
    model['geometry_sha256']=hashlib.sha256(json.dumps(model,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    task={'name':title,'description':description,'scene':scene,'start':start,'end':end,'start_direction':ds,'end_direction':de,
          'diameter_mm':8,'wall_mm':1,'radius_mm':25,'min_straight_mm':20,'clearance_mm':6,
          'extra_obstacles':[],'algorithm':algorithm,
          'planner_options':{'seed':7,'time_limit_s':5,'max_iterations':18000,'grid_step_mm':20,'attempts':3}}
    return {'model':model,'task':task,'validation_witness':witness}

def scene_catalog():
    from complex_scenes import SPECS as COMPLEX_SPECS
    return [{'id':x[0],'name':x[1],'description':x[2]} for x in SPECS+COMPLEX_SPECS]

def scene_examples():
    from complex_scenes import single_examples
    return [build_scene({'id':s[0]})['task'] for s in SPECS]+single_examples()
