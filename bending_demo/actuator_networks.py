"""Photo-inspired, equipment-mounted network fixtures (illustrative dimensions).

The photo supplies the assembly layout, never the pneumatic connection diagram.
The three-port supply and isolated A/B circuits below are explicit demo assumptions.
"""
import copy, hashlib, json

REALISTIC_SCENE_IDS=('network_front_supply','network_front_dual','network_front_retrofit')
CLEAN_SCENE_IDS=('network_front_clean_supply','network_front_clean_dual')
SCENE_IDS=REALISTIC_SCENE_IDS+CLEAN_SCENE_IDS

def build_model(scene):
    from scenes import build_scene
    clean=scene['id'] in CLEAN_SCENE_IDS
    p=scene['parameters'];dy=-p['accessory_forward_mm'];dz=p['accessory_lift_mm']
    legacy=build_scene({'id':'compact_front','parameters':{**p,'existing_tube':False}})['model']
    model=copy.deepcopy(legacy);model['scene']=scene
    model['parts']=[x for x in model['parts'] if x['id'] not in ('start-fitting','end-fitting')]
    parts=model['parts'];obstacles=model['obstacles'];ports=[]
    def box(id_,label,center,size,color='#8497a8',category='equipment'):
        lo=[c-s/2 for c,s in zip(center,size)];hi=[c+s/2 for c,s in zip(center,size)]
        parts.append(dict(id=id_,label=label,shape='box',center=center,size=size,color=color,category=category,collision=True))
        obstacles.append(dict(id=id_+'/body',min=lo,max=hi))
    def mounted(id_,label,host,position,group,axis=(0,-1,0),length=36):
        position=[position[0],position[1]+(dy if host!='actuator' else 0),position[2]+(dz if host!='actuator' else 0)]
        back=[position[k]-length*axis[k] for k in range(3)];owner='port-'+id_
        parts.append(dict(id=owner,label=label+' · 设备转接嘴',shape='cylinder',a=back,b=position,radius=7,
                          color='#bc9759',category='connection',collision=True))
        ax=max(range(3),key=lambda k:abs(axis[k]))
        obstacles.append(dict(id=owner+'/body',min=[min(back[k],position[k])-(0 if k==ax else 7) for k in range(3)],
                              max=[max(back[k],position[k])+(0 if k==ax else 7) for k in range(3)]))
        ports.append(dict(id=id_,label=label,position=position,axis=list(axis),group=group,owner=owner,
                          insertion_mm=12,min_straight_mm=25,component=host))
    mounted('REG','减压器出口','filter-head',[-180,-129,232],'SUPPLY',axis=(-1,0,0))
    mounted('SV-P','电磁阀供气 P','solenoid-body',[-34,-196,174],'SUPPLY')
    mounted('POS-P','定位器供气 P','positioner',[128,-197,190],'SUPPLY')
    if scene['id'] not in ('network_front_supply','network_front_clean_supply'):
        mounted('SV-A','电磁阀工作口 A','solenoid-body',[-32,-196,205],'A')
        mounted('ACT-A','执行器气口 A','actuator',[-205,-115,190],'A',length=50)
        mounted('SV-B','电磁阀工作口 B','solenoid-body',[13,-196,180],'B')
        mounted('ACT-B','执行器气口 B','actuator',[205,-115,254],'B',length=50)
    if clean:
        # Only actual mounting hardware: bridge the gaps between the body,
        # accessory plate and accessories. No detached test obstacles.
        plate_back=-83+dy;body_front=-71
        if plate_back<body_front:
            lo=max(151,142+dz);hi=min(295,282+dz)
            for x in (-135,135):
                for z in (lo+18,hi-18):
                    box(f'plate-mount-{x}-{z:g}','附件背板安装垫座',
                        [x,(plate_back+body_front)/2,z],[16,body_front-plate_back,16])
        for id_,x,back,z in (('filter',-115,-103,232),('solenoid',-14,-104,190),('positioner',103,-103,227)):
            box(id_+'-mount','附件背板连接座',[x,(back-97)/2+dy,z+dz],[28,-97-back,24])
        box('filter-gauge-mount','减压器压力表安装接头',[-115,-158+dy,238+dz],[12,6,12],'#bc9759')
    else:
        # Additional installation rails belong to the original challenge scenes.
        box('lower-rail','附件下侧安装横梁',[0,-166+dy,112+dz],[430,12,14])
        for x in (-196,196):box('rail-support-'+str(x),'横梁支撑',[x,-121+dy,134+dz],[14,90,14])
    if scene['id']=='network_front_retrofit':
        box('screen-service','定位器拆盖维护空间',[103,-200+dy,243+dz],[100,64,80],'#d7a552','keepout')
        box('knob-service','减压旋钮操作空间',[-115,-181+dy,289+dz],[65,52,44],'#d7a552','keepout')
        box('front-stay','前侧加装支架',[-63,-245,222],[16,18,134],'#475e70')
    model['ports']=ports
    model['title']={'network_front_supply':'执行器实景布局 · 三口供气分支','network_front_dual':'执行器实景布局 · 供气及 A/B 独立工作气路',
                    'network_front_retrofit':'执行器实景布局 · 已装管与维护避让',
                    'network_front_clean_supply':'干净执行器实景 · 三口供气',
                    'network_front_clean_dual':'干净执行器实景 · 七口三组气路'}[scene['id']]
    model['description']='气口安装在实际绘制部件的转接嘴上；照片参考布局，尺寸、气路连接和接头均为可编辑示意。'
    model['source'].update(connection_contact='仅指定设备转接嘴的轴向插接段允许接触；设备其余包络仍参与避障',
        circuit_assumptions='SUPPLY 为减压器至电磁阀/定位器；A 与 B 为彼此隔离的工作支路；压力表表盘没有管路接口。不是从照片识别出的真实气路')
    if clean:
        model['description']='仅阀体、执行机构、安装在机构上的附件、实际安装支撑及设备气口；不含额外护架、维护禁区或已有管路。尺寸及气路为可编辑示意。'
        model['source']['environment']='clean_equipment_only'
    model.pop('geometry_sha256',None)
    model['geometry_sha256']=hashlib.sha256(json.dumps(model,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    return {'model':model,'task':dict(name=model['title'],description=model['description'],scene=scene,ports=ports,
        schema_version='tube-network/1.0',diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=20,clearance_mm=6,algorithm='rrt_connect')}

def realistic_examples():
    from scenes import build_scene
    out=[]
    for i,key in enumerate(REALISTIC_SCENE_IDS):
        model=build_scene({'id':key})['model']
        task=dict(name=['实景① 贴装三口供气 · 三通与设备口弯头','实景② 七口三组气路 · 供气与 A/B 交错',
                        '实景③ 改装避障 · 已装管 / 维护空间'][i],
            description=['减压器、电磁阀、定位器三个接口；比较前侧、左右侧及上下区域的三通位置、姿态和设备口90°弯头。',
                         '供气三口 + A/B 各两口，共七口三组。端盖两侧都需要管路，禁止供气、A、B 之间串接。压力表表盘无接口。',
                         '沿用七口三组，增加前侧支架、已装仪表管和拆盖操作空间，观察接头位置与管路绕行如何变化。'][i],
            schema_version='tube-network/1.0',example_category='贴近照片的执行器场景',scene=model['scene'],ports=model['ports'],
            diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,algorithm='rrt_connect',
            planner_options=dict(seed=17,time_limit_s=.6,max_iterations=12000,grid_step_mm=20,attempts=1),
            network_options=dict(time_limit_s=120,max_layouts=48,beam_width=2,layout_step_mm=20,port_escape_mm=50,
                layout_strategy='feedback',stop_after_first_solution=False,
                allow_kinds=['tee','cross','elbow'],bounds=[[-380,-420,30],[380,-90,480]],
                mounting_zones=[dict(name='前侧贴装区',group='SUPPLY',min=[-200,-300,145],max=[200,-245,310]),
                                dict(name='左侧安装区',group='SUPPLY',min=[-320,-280,160],max=[-230,-160,320]),
                                dict(name='右侧安装区',group='SUPPLY',min=[230,-280,160],max=[320,-160,320]),
                                dict(name='下侧安装区',group='SUPPLY',min=[-200,-320,40],max=[200,-240,100]),
                                dict(name='上侧安装区',group='SUPPLY',min=[-200,-320,370],max=[200,-240,430])]),
            evaluation=dict(profile='balanced',large_c_deg=90,large_b_deg=60,compactness_weight=.2))
        for port in task['ports']:
            if port['id'] in ('REG','ACT-A','ACT-B'):port['adapter']='auto'
        if i==2:
            task['capsules']=[dict(id='已有仪表管-横段',a=[-194,-260,252],b=[126,-260,252],radius=4),
                              dict(id='已有仪表管-立段',a=[146,-260,272],b=[146,-260,343],radius=4)]
            # Round the installed elbow, retaining a capsule for every arc chord.
            import math
            arc=[[126+20*math.sin(t*math.pi/18),-260,272-20*math.cos(t*math.pi/18)] for t in range(10)]
            task['capsules'] += [dict(id='已有仪表管-弯段'+str(j),a=a,b=b,radius=4.08) for j,(a,b) in enumerate(zip(arc,arc[1:]))]
        out.append(task)
    return out

def clean_examples():
    """The same explicit circuits on equipment without added challenge geometry."""
    from scenes import build_scene
    from network_baseline import preset
    out=[]
    for i,(key,base) in enumerate(zip(CLEAN_SCENE_IDS,realistic_examples())):
        task=copy.deepcopy(base);model=build_scene({'id':key})['model']
        task.update(name=['干净实景① 三口供气 · 仅设备与附件','干净实景② 七口三组 · 仅设备与附件'][i],
            description=['减压器、电磁阀、定位器三口供气；仅设备本体与安装附件参与避障，比较三通位置和设备口弯头。',
                         '供气三口与 A/B 两组工作支路，共七口三组；仅设备本体与安装附件参与避障，观察完整贴装布管。'][i],
            example_category='干净执行器场景',scene=model['scene'],ports=model['ports'],extra_obstacles=[],capsules=[])
        for port in task['ports']:
            if port['id'] in ('REG','ACT-A','ACT-B'):port['adapter']='auto'
        out.append(preset(task))
    return out

def assembly_examples():
    """Photo-inspired physical interfaces; explicit demo circuits, not inferred P&ID."""
    tasks=realistic_examples();a=copy.deepcopy(tasks[0]);b=copy.deepcopy(tasks[1])
    a.update(name='装配① 三口供气 · 三通与设备口转向',
        description='减压器、电磁阀和定位器三口供气；比较前侧/上下安装区、三通的三个平面、设备口弯头。规整偏好衡量斜直段与非90°弯。',
        algorithm='templates',evaluation={'profile':'neat','compactness_weight':.2})
    a['network_options'].update(allow_kinds=['tee','elbow'],max_layouts=24,time_limit_s=60)
    b.update(name='装配② 双作用执行器 · 两组独立端口弯头',
        description='A/B工作气路保持独立；两侧执行器口明确要求设备口90°弯头，自动比较可行出口朝向。接头与设备之间是安装连接，不生成零长度假管。',
        algorithm='templates',evaluation={'profile':'neat','compactness_weight':.2})
    b['ports']=[x for x in b['ports'] if x['group'] in ('A','B')]
    for port in b['ports']:port['adapter']='required' if port['id'].startswith('ACT-') else 'direct'
    b['network_options'].update(allow_kinds=['elbow'],max_layouts=16,time_limit_s=60,mounting_zones=[])
    for task in (a,b):task['example_category']='照片参考装配场景'
    return [a,b]
