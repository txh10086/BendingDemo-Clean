"""The selected network preset; resolution stays outside the UI and tube solver."""
import copy
import json
from pathlib import Path

ALGORITHM = 'network_baseline'
VERSION = 'clean-equipment/20261013'
PLANNER = dict(seed=7, time_limit_s=1, max_iterations=12000, grid_step_mm=20, attempts=1)
NETWORK = dict(time_limit_s=40, max_layouts=80, beam_width=2, layout_step_mm=20,
               layout_strategy='feedback', effort_policy='adaptive',
               joint_pose_search=True, stop_after_first_solution=False)
EVALUATION = dict(profile='length_bends')
_path = Path(__file__).parent/'experiment_fixtures/workbench_defaults.json'
SELECTED = json.loads(_path.read_text('utf-8')) if _path.exists() else {}
if SELECTED:
    VERSION = SELECTED['version']
    PLANNER = SELECTED['global_defaults']['planner_options']
    NETWORK = SELECTED['global_defaults']['network_options']
    EVALUATION = SELECTED['global_defaults']['evaluation']


def descriptor():
    from algorithms import catalog
    available = {a['id']: a['available'] for a in catalog()}
    recommendations=copy.deepcopy(SELECTED.get('network', {}))
    for entry in recommendations.values():
        for row in entry.get('by_style', {}).values():row['settings']['clearance_mm']=1
    return dict(id=ALGORITHM, label='当前基线 · 按走管要求选择', network_only=True,
                available=available.get('astar', False) and available.get('eit_star', False),
                source='本项目网络基线', version=VERSION, license='project', source_url='',
                description='空间走管使用 EIT*，横平竖直使用 A*；内置场景采用全场景比较后保留的推荐参数。手动参数保持优先，可主动恢复本场景推荐。',
                recommendations=recommendations,
                defaults=dict(clearance_mm=1, planner_options=copy.deepcopy(PLANNER),
                              network_options=copy.deepcopy(NETWORK), evaluation=copy.deepcopy(EVALUATION)))


def preset(task):
    """Promote an equipment preset without changing its physical input."""
    result = copy.deepcopy(task)
    entry = SELECTED.get('network', {}).get(task.get('name'), {})
    chosen = entry.get('by_style', {}).get(task.get('routing_style', 'algorithm_default'))
    if chosen:
        for field, value in chosen['settings'].items():
            result[field] = {**result.get(field, {}), **copy.deepcopy(value)} if field in ('planner_options', 'network_options') else copy.deepcopy(value)
        return result
    result.update(algorithm=ALGORITHM, routing_style=task.get('routing_style', 'algorithm_default'),
                  evaluation=copy.deepcopy(EVALUATION))
    result['planner_options'] = {**task.get('planner_options', {}), **PLANNER}
    result['network_options'] = {**task.get('network_options', {}), **NETWORK}
    return result


def single_preset(task):
    """Apply only an explicitly constructed built-in's measured recommendation."""
    result = copy.deepcopy(task)
    chosen = SELECTED.get('single', {}).get(task.get('name'))
    if chosen:
        for field, value in chosen['settings'].items():
            result[field] = {**result.get(field, {}), **copy.deepcopy(value)} if field == 'planner_options' else copy.deepcopy(value)
        if 'evaluation' not in chosen['settings']:
            result.pop('evaluation', None)
    return result


def resolve(task):
    """Fill absent baseline values only; explicit algorithms retain their semantics."""
    if task.get('algorithm', ALGORITHM) != ALGORITHM:
        return task
    result = copy.deepcopy(task)
    result['algorithm'] = 'astar' if task.get('routing_style') == 'equipment_axes_90deg' else 'eit_star'
    for field, defaults in (('planner_options', PLANNER), ('network_options', NETWORK)):
        if field not in result:
            result[field] = copy.deepcopy(defaults)
        elif isinstance(result[field], dict):
            result[field] = {**defaults, **result[field]}
    evaluation = result.get('evaluation')
    if evaluation is None:
        result['evaluation'] = copy.deepcopy(EVALUATION)
    elif isinstance(evaluation, dict):
        result['evaluation'] = copy.deepcopy(evaluation) if 'profile' in evaluation else {**EVALUATION, **evaluation}
    return result


def new_task_defaults(task):
    """Defaults for newly selected built-ins only; saved/imported inputs bypass this."""
    from fitting_catalog import is_manufacturer
    result=copy.deepcopy(task)
    result['clearance_mm']=1
    if is_manufacturer(result.get('fitting_catalog')) and not result.get('connections') and not result.get('locked_fittings'):
        for port in result.get('ports',[]):
            if port.get('adapter')!='required' and port.get('scan_contact_mode') not in ('existing_fitting','installed_outlet'):
                port['adapter']='auto'
    return result
