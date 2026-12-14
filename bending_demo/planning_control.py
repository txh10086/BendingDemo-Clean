"""Cooperative task budget/cancellation, isolated by thread context."""
import contextlib,contextvars,functools,subprocess,time
from collections import Counter
_state=contextvars.ContextVar('planning_control',default=None)
_profile=contextvars.ContextVar('planning_profile',default=None)
_search_work=contextvars.ContextVar('search_work',default=None)

class SearchWorkExhausted(Exception):pass

@contextlib.contextmanager
def search_work_scope(limit):
    work={'used':0,'limit':limit};token=_search_work.set(work)
    try:yield work
    finally:_search_work.reset(token)

def charge_search_work():
    # One generated graph edge or one segment collision query is one unit.
    # Rejected work is charged too. This scope never outlives a single search.
    work=_search_work.get()
    if work is not None:
        if work['used']>=work['limit']:raise SearchWorkExhausted
        work['used']+=1

def counter_snapshot():
    p=_profile.get()
    return dict(p.counters) if p else {}

class Profile:
    """One task-local clock. Exclusive times can be added; inclusive times cannot."""
    def __init__(self):
        self.stages={};self.counters=Counter();self.observations=Counter();self.stack=[]
    def snapshot(self):
        return {'stages':{k:{'calls':v[0],'inclusive_ms':round(v[1]*1000,3),
                            'exclusive_ms':round(v[2]*1000,3)} for k,v in self.stages.items()},
                'counters':dict(self.counters),'observations_ms':{k:round(v,3) for k,v in self.observations.items()},
                'timing_note':'Stages are nested: sum exclusive_ms only. Native times are included in native_process; IPC residual includes process startup, JSON and scheduling.'}

@contextlib.contextmanager
def stage(name):
    p=_profile.get()
    if p is None:
        yield;return
    frame=[time.perf_counter(),0.];p.stack.append(frame)
    try:yield
    finally:
        elapsed=time.perf_counter()-frame[0];p.stack.pop()
        row=p.stages.setdefault(name,[0,0.,0.]);row[0]+=1;row[1]+=elapsed;row[2]+=max(0.,elapsed-frame[1])
        if p.stack:p.stack[-1][1]+=elapsed

def timed(name):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapped(*args,**kwargs):
            with stage(name):return fn(*args,**kwargs)
        return wrapped
    return decorate

def profiled(fn):
    @functools.wraps(fn)
    def wrapped(*args,**kwargs):
        if _profile.get() is not None:return fn(*args,**kwargs)
        p=Profile();token=_profile.set(p)
        try:
            with stage('total'):result=fn(*args,**kwargs)
            result.setdefault('execution',{})['profile']=p.snapshot()
            return result
        finally:_profile.reset(token)
    return wrapped

def count(name,value=1):
    p=_profile.get()
    if p is not None:p.counters[name]+=value

def observe_ms(name,value):
    p=_profile.get()
    if p is not None:p.observations[name]+=max(0.,value)
class SearchStopped(Exception):
    def __init__(self,reason):super().__init__(reason);self.reason=reason
@contextlib.contextmanager
def scope(cancel=None,deadline=None):
    parent=_state.get()
    if parent:
        cancel=cancel if cancel is not None else parent[0]
        if parent[1] is not None:deadline=min(deadline,parent[1]) if deadline is not None else parent[1]
    token=_state.set((cancel,deadline))
    try:yield
    finally:_state.reset(token)
def check():
    state=_state.get()
    if state:
        cancel,deadline=state
        if cancel is not None and cancel.is_set():raise SearchStopped('cancelled')
        if deadline is not None and time.monotonic()>=deadline:raise SearchStopped('budget_exhausted')
def remaining(default):
    check();state=_state.get()
    return min(default,max(.001,state[1]-time.monotonic())) if state and state[1] else default
@timed('native_process')
def process(command,payload,timeout):
    check();proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    started=time.monotonic();first=True
    try:
        while True:
            check()
            if time.monotonic()-started>=timeout:raise subprocess.TimeoutExpired(command,timeout)
            try:
                stdout,stderr=proc.communicate(payload if first else None,timeout=.05)
                return subprocess.CompletedProcess(command,proc.returncode,stdout,stderr)
            except subprocess.TimeoutExpired:first=False
    finally:
        if proc.poll() is None:proc.kill();proc.communicate()
