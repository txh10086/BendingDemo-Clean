"""Installed centreline die radii, explicitly confirmed by the user 2026-11-11."""
PROFILE_ID='onsite_fixed/1.0'
RADII_MM={8.:25.,10.:20.,12.:40.}


def check_profile(profile,diameter,radius):
    from planner import InputError
    if profile is None:return
    if profile!=PROFILE_ID:raise InputError('未知弯模配置；历史或自定义任务请省略 bend_die_profile')
    required=RADII_MM.get(float(diameter))
    if required is None:raise InputError('现场固定弯模仅支持8、10、12 mm管径')
    if abs(radius-required)>1e-8:
        raise InputError(f'现场{diameter:g} mm管对应固定中心线R{required:g}弯模，不能使用R{radius:g}')


def description():
    return dict(id=PROFILE_ID,radii_mm={str(int(d)):r for d,r in RADII_MM.items()},
                radius_basis='tube_centerline',source='user_confirmed_2026-11-11',
                label='现场固定弯模：8 mm/R25，10 mm/R20，12 mm/R40')
