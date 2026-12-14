"""Editable, illustrative network fixtures. No pneumatic flow claim from photos."""
import copy

def port(id_,position,axis,group='G1'):
    return dict(id=id_,position=position,axis=axis,group=group,min_straight_mm=25,insertion_mm=0)

def base(name,description,ports):
    return dict(name=name,description=description,schema_version='tube-network/1.0',ports=ports,
        diameter_mm=8,wall_mm=1,radius_mm=25,min_straight_mm=20,clearance_mm=6,
        scene={'id':'compact_front'},algorithm='rrt_connect',
        planner_options=dict(seed=7,time_limit_s=.5,max_iterations=6000,grid_step_mm=20,attempts=2),
        network_options=dict(time_limit_s=60,max_layouts=12,beam_width=8,layout_step_mm=20),
        evaluation=dict(profile='balanced',large_c_deg=90,large_b_deg=60))

def examples():
    a=base('网络① 一进二出 · 自动三通',
        '三个示意气口位于执行机构前方。自动放置三通，拆成三根独立管；S、U1、U2属于同组。',
        [port('S',[-240,-480,220],[1,0,0]),port('U1',[240,-480,220],[-1,0,0]),port('U2',[0,-240,220],[0,-1,0])])
    a['network_options']['allow_kinds']=['tee']
    b=base('网络② 一进三出 · 四通与三通',
        '比较一个四通和两个三通的不同接法。采用相同的气口位置、预算与评价基准。',
        [port('S',[-320,-560,220],[1,0,0]),port('U1',[320,-560,220],[-1,0,0]),
         port('U2',[0,-280,220],[0,-1,0]),port('U3',[0,-840,220],[0,1,0])])
    b['network_options']['allow_kinds']=['cross','tee']
    c=base('网络③ 一进四出 · 分配块与三通链',
        '五口网络比较四出分配块与三通链。未用孔会配堵头并计入接头和密封点。',
        [port('S',[0,-1500,220],[0,1,0])]+[port('U'+str(i+1),[x,-260,220],[0,-1,0]) for i,x in enumerate((-210,-70,70,210))])
    c['network_options']['allow_kinds']=['manifold4','tee']
    c['fitting_specs']={'manifold4':{'pitch_mm':140}}
    d=base('网络④ 两组独立气路 · 禁止串接',
        'A、B两组在相邻空间各自连接。不同颜色代表不同气路；跨组连接会被拒绝。',
        [port('A-S',[-220,-490,180],[1,0,0],'A'),port('A-U',[220,-490,180],[-1,0,0],'A'),
         port('B-S',[-220,-490,270],[1,0,0],'B'),port('B-U',[220,-490,270],[-1,0,0],'B')])
    d['network_options']['max_layouts']=6
    e=copy.deepcopy(a);e.update(name='网络⑤ 已有管路 · 锁定三通',
        description='三通T锁定在指定坐标与姿态。前方灰蓝色既有管路作为胶囊障碍，支管需要避让。')
    e['ports'][0]['position'][1]=e['ports'][1]['position'][1]=-720
    e['locked_fittings']=[dict(id='T',kind='tee',center=[0,-720,220],orientation=0,group='G1')]
    e['capsules']=[dict(id='existing-1',a=[-70,-460,220],b=[70,-460,220],radius=4)]
    e['network_options']['max_layouts']=1
    f=base('网络⑥ 安装拐角 · 弯头与直通分段',
        '锁定弯头L与直通J，在安装拐角内分段连接。每根管独立下料，单管长度上限300 mm。',
        [port('S',[-420,-600,220],[1,0,0]),port('U1',[0,-290,220],[0,-1,0])])
    # L socket 0 faces +X; orientation below is a proper 180-degree rotation:
    from fittings import ROTATIONS,mv
    ori=next(i for i,r in enumerate(ROTATIONS) if mv(r,[1,0,0])==[-1,0,0] and mv(r,[0,1,0])==[0,1,0])
    f['locked_fittings']=[dict(id='J',kind='union',center=[-210,-600,220],orientation=0,group='G1'),
                          dict(id='L',kind='elbow',center=[0,-600,220],orientation=ori,group='G1')]
    f['connections']=[['S','J/0'],['J/1','L/0'],['L/1','U1']]
    f['machine_limits']={'max_length_mm':300}
    f['extra_obstacles']=[dict(id='corner-lower',min=[-440,-670,180],max=[80,-640,260]),
        dict(id='corner-side',min=[50,-640,180],max=[80,-270,260])]
    f['network_options']['max_layouts']=1
    g=copy.deepcopy(a);g.update(name='网络⑦ 必需支路封堵 · 不完整诊断',
        description='U2前方被实体障碍封住。保留已成功支路和未完成连接，整网不得标为通过。')
    g['extra_obstacles']=[dict(id='sealed-outlet',min=[-35,-278,185],max=[35,-225,255])]
    g['network_options'].update(max_layouts=3,time_limit_s=12,beam_width=2)
    return [a,b,c,d,e,f,g]

BASIC_EXAMPLES=examples()
from actuator_networks import realistic_examples
EXAMPLES=BASIC_EXAMPLES+realistic_examples()
from complex_scenes import network_examples as complex_examples
EXAMPLES.extend(complex_examples())
from actuator_networks import assembly_examples
EXAMPLES.extend(assembly_examples())
from actuator_networks import clean_examples
EXAMPLES.extend(clean_examples())
from pathlib import Path
import json
_complex_fixture=Path(__file__).parent/'experiment_fixtures'/'complex_network_examples.json'
EXAMPLES.extend(json.loads(_complex_fixture.read_text('utf-8')))
from network_baseline import preset, SELECTED
if SELECTED:
    EXAMPLES=[preset(task) for task in EXAMPLES]
from fitting_catalog import examples as manufacturer_examples
MANUFACTURER_EXAMPLES=manufacturer_examples(EXAMPLES)
