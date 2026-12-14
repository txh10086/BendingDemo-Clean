"""Three paired complex fixtures; fixed geometry shared by every backend.

Single-pipe tasks connect the positioner service outlet S to actuator port E.
Network tasks use the supply/work ports on the same assembly. Comparisons are
within each mode; lengths across one pipe and a whole network are not equivalent.
"""
import copy, hashlib, json

SPECS = [
    ('benchmark_bridge', '复杂评测① 双层桥架与侧置接线箱',
     '侧置接线箱、上下横梁及既有仪表管；单管连接定位器和执行器，多口为三口供气分支。'),
    ('benchmark_crossing', '复杂评测② 检修门与交叉管路',
     '附件前移并抬高，加入检修门空间、前支撑与交叉已装管；多口含供气与 A 两组独立气路。'),
    ('benchmark_service', '复杂评测③ 七口三气路与贴装汇流',
     '供气、A、B 三组共七口，叠加维护空间、护架和既有管；比较前侧与上下接头安装位置。'),
]
SCENE_IDS = tuple(x[0] for x in SPECS)
PARAMETERS = [
    dict(accessory_forward_mm=20, accessory_lift_mm=10, maintenance_margin_mm=0, existing_tube=False),
    dict(accessory_forward_mm=40, accessory_lift_mm=35, maintenance_margin_mm=0, existing_tube=False),
    dict(accessory_forward_mm=60, accessory_lift_mm=20, maintenance_margin_mm=0, existing_tube=False),
]


def build_model(scene):
    from scenes import build_scene
    index = SCENE_IDS.index(scene['id'])
    source_id = ('network_front_supply', 'network_front_dual', 'network_front_retrofit')[index]
    model = copy.deepcopy(build_scene({'id': source_id, 'parameters': scene['parameters']})['model'])
    single = build_scene({'id': 'compact_front', 'parameters': scene['parameters']})
    # Keep the original pair of service connections for the single-pipe task.
    model['parts'].extend(copy.deepcopy([p for p in single['model']['parts']
                                        if p['id'] in ('start-fitting', 'end-fitting')]))
    network_ports = model['ports']
    if index == 1:
        network_ports = [p for p in network_ports if p['group'] != 'B']
    model['network_ports'] = network_ports
    model['ports'] = single['model']['ports'] + network_ports
    if index == 2:
        # The service cover must remain removable. Use the lower outlet on the
        # positioner, below that keepout, instead of placing S inside the cover.
        outlet_z=190+scene['parameters']['accessory_lift_mm']
        single['task']['start'][2]=outlet_z
        model['ports'][0]['position'][2]=outlet_z
        for part in model['parts']:
            if part['id']=='start-fitting':
                part['a'][2]=outlet_z;part['b'][2]=outlet_z
    model['scene'] = scene
    model['title'], model['description'] = SPECS[index][1:]
    def box(id_, label, center, size, keepout=False):
        model['parts'].append(dict(id=id_, label=label, shape='box', center=center, size=size,
                                   color='#d7a552' if keepout else '#697f92',
                                   category='keepout' if keepout else 'equipment', collision=True))
        model['obstacles'].append(dict(id=id_+'/'+label,
                                      min=[v-s/2 for v,s in zip(center,size)],
                                      max=[v+s/2 for v,s in zip(center,size)]))
    if index == 0:
        box('bench-junction-box', '侧置接线箱', [-305,-75,240], [70,80,180])
        box('bench-upper-tray', '上层桥架', [0,-175,382], [500,65,18])
        box('bench-lower-tray', '下层安装横梁', [0,-320,100], [500,20,18])
        caps = [dict(id='既有管-上横段', a=[-230,-305,365], b=[195,-305,365], radius=4),
                dict(id='既有管-右立段', a=[195,-305,365], b=[195,-305,415], radius=4)]
    elif index == 1:
        box('bench-service-door', '检修门开启空间', [125,-245,340], [78,78,55], True)
        box('bench-front-pillar', '前侧安装立柱', [-76,-335,245], [18,22,180])
        box('bench-side-box', '侧置电气盒', [290,-130,258], [65,110,130])
        caps = [dict(id='既有管-横向', a=[-245,-330,320], b=[230,-330,320], radius=4),
                dict(id='既有管-纵向', a=[-240,-385,150], b=[-240,-225,150], radius=5)]
    else:
        box('bench-left-guard', '左侧防护立柱', [-300,-170,244], [20,110,250])
        box('bench-right-guard', '右侧防护立柱', [290,-180,244], [20,110,250])
        box('bench-service-low', '下部检修空间', [85,-230,100], [120,65,55], True)
        caps = [dict(id='既有管-正面横向', a=[-240,-345,300], b=[220,-345,300], radius=4),
                dict(id='既有管-右侧上升', a=[220,-345,300], b=[220,-345,390], radius=4),
                dict(id='既有管-下部横向', a=[-230,-305,135], b=[120,-305,135], radius=4)]
    for c in caps:
        model['parts'].append(dict(id=c['id'], label=c['id'], shape='tube', points=[c['a'],c['b']],
                                   radius=c['radius'], color='#6e8299', category='installed_tube', collision=True))
    model['capsules'] = caps
    model['source'].update(benchmark='complex-paired/1.0', dimensions='可编辑示意尺寸',
        paired_modes='相同装配；单管 S/E 为定位器至执行器的独立支路，多口采用供气及工作气口；不跨模式直接比较总长度')
    model.pop('geometry_sha256', None)
    model['geometry_sha256'] = hashlib.sha256(json.dumps(model,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    task = copy.deepcopy(single['task'])
    task.update(name=model['title']+' · 单管', description=model['description'], scene=scene, capsules=caps,
                diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,
                algorithm='rrt_connect', evaluation=dict(profile='balanced',large_c_deg=90,large_b_deg=60),
                planner_options=dict(seed=17,time_limit_s=10,max_iterations=100000,grid_step_mm=25,attempts=4))
    return dict(model=model,task=task)


def single_examples():
    from scenes import build_scene
    return [build_scene(dict(id=key,parameters=PARAMETERS[i]))['task'] for i,key in enumerate(SCENE_IDS)]


def network_examples():
    from scenes import build_scene
    result=[]
    for i,key in enumerate(SCENE_IDS):
        model=build_scene(dict(id=key,parameters=PARAMETERS[i]))['model']
        task=dict(name=model['title']+' · 多气口', description=model['description'], example_category='复杂评测场景',
                  benchmark_scene=key, schema_version='tube-network/1.0', scene=model['scene'],
                  ports=copy.deepcopy(model['network_ports']), capsules=copy.deepcopy(model['capsules']),
                  diameter_mm=8,wall_mm=1,radius_mm=5,min_straight_mm=2,clearance_mm=2,algorithm='rrt_connect',
                  evaluation=dict(profile='balanced',large_c_deg=90,large_b_deg=60,compactness_weight=.2),
                  planner_options=dict(seed=17,time_limit_s=.6,max_iterations=12000,grid_step_mm=25,attempts=1),
                  network_options=dict(time_limit_s=120,max_layouts=48,beam_width=2,layout_step_mm=20,
                      layout_strategy='feedback',stop_after_first_solution=False,port_escape_mm=60,allow_kinds=['tee','cross','elbow'],
                      bounds=[[-480,-560,0],[480,-90,540]],
                      mounting_zones=[
                          dict(name='前侧贴装区',group='SUPPLY',min=[-210,-420,180],max=[210,-320,350]),
                          dict(name='下置汇流安装区',group='SUPPLY',min=[-210,-420,30],max=[210,-340,90]),
                          dict(name='上置分支安装区',group='SUPPLY',min=[-210,-420,420],max=[210,-340,490])]))
        if i==2:
            task['network_options']['allow_kinds']=['tee','cross','manifold4','elbow']
            task['fitting_specs']={'manifold4':{'pitch_mm':80}}
        for port in task['ports']:
            if port['id'] in ('REG','ACT-A','ACT-B'):port['adapter']='auto'
        result.append(task)
    return result
