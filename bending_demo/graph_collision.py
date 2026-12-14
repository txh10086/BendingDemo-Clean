"""Graph-owned native collision checker with an exact Python fallback.

The kernel matches CPython 3.12 arithmetic; final fillet validation stays shared.
"""
import ctypes, platform, sys
from pathlib import Path
import collision
from planning_control import check, charge_search_work, count, timed
DLL=Path(__file__).resolve().parent/'native/bin/graph_collision.dll'
_LIBRARY=None

def library():
    global _LIBRARY
    if _LIBRARY is None:
        if platform.python_implementation() != "CPython" or sys.version_info[:2] != (3, 12):
            raise RuntimeError("The native collision kernel matches CPython 3.12 summation only")
        loaded = ctypes.CDLL(str(DLL))
        loaded.graph_collision_abi.argtypes = []
        loaded.graph_collision_abi.restype = ctypes.c_int
        if loaded.graph_collision_abi() != 1:
            raise RuntimeError("Unexpected collision ABI")
        query = loaded.graph_segment_blocker
        query.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.c_int,
                          ctypes.POINTER(ctypes.c_double), ctypes.c_int] + [ctypes.c_double] * 6
        query.restype = ctypes.c_int
        loaded.graph_segment_distance_check.argtypes = [ctypes.POINTER(ctypes.c_double)]
        loaded.graph_segment_distance_check.restype = ctypes.c_double
        _LIBRARY = loaded
    return _LIBRARY


class NativeEnvironment:
    @timed("search_collision_prepare")
    def __init__(self, env):
        check()
        if any(o.get('geometry') for o in env):
            raise RuntimeError('Shaped obstacles require the shared FCL checker')
        self.query = library().graph_segment_blocker
        self.box_count = len(env)
        capsules = getattr(env, "capsules", [])
        self.capsule_count = len(capsules)
        boxes = [v for box in env for field in ("min", "max") for v in box[field]]
        values = [v for c in capsules
                  for group in (c["a"], c["b"], [c["radius"]], c["min"], c["max"]) for v in group]
        self.boxes = (ctypes.c_double * len(boxes))(*boxes)
        self.capsules = (ctypes.c_double * len(values))(*values)
        self.ids = [b.get("id") for b in env] + [c.get("id") for c in capsules]
        count("native_collision_environment_builds")
        count("native_collision_environment_boxes", self.box_count)
        count("native_collision_environment_capsules", self.capsule_count)

    @timed("segment_collision")
    def clear(self, a, b):
        check()
        charge_search_work()
        count("segment_collision_queries")
        blocker = self.query(self.boxes, self.box_count, self.capsules, self.capsule_count,
                             a[0], a[1], a[2], b[0], b[1], b[2])
        count("native_segment_queries")
        if blocker >= 0:
            if blocker >= len(self.ids):
                raise RuntimeError("Invalid native collision index")
            collision.blocked(self.ids[blocker])
            count("segment_collision_rejections")
            return False
        if blocker != -1:
            raise RuntimeError("Invalid native collision status")
        return True


def checker(env):
    if any(o.get('geometry') for o in env):
        # The legacy box-only DLL must never turn a shaped obstacle back into
        # its broad-phase box. Narrow-phase queries use the shared FCL DLL.
        return lambda a,b: collision.clear_segment(a,b,env), 'FCL/0.7.0 + legacy boxes/capsules'
    try:
        native=NativeEnvironment(env)
        return native.clear, 'graph_collision/1.0'
    except (OSError, RuntimeError) as error:
        count('native_collision_fallbacks')
        return lambda a,b: collision.clear_segment(a,b,env), 'python: '+str(error)
