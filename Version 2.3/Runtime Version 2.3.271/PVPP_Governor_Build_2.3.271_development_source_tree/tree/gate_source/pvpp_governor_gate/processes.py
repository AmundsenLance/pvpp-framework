"""Supervised process topology: deny-only (build 258) and, with a host factory, Runtime-hosting (build 260)."""
import hashlib
import json
import math
import multiprocessing
import os
import resource
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from .config import ModeHeld, check_operating_mode, check_principal_names, MISSING
from .gate import Gate, UNIT_ROUTE, response
from .projection import failure_outcome
from .validation import BoundaryError, canonical, snapshot

def _rpc(conn, message, timeout=2):
    try:
        conn.send(message)
        if not conn.poll(timeout):
            raise TimeoutError('foundation process timeout')
        return conn.recv()
    except (EOFError,BrokenPipeError,ConnectionResetError) as error:
        raise OSError('foundation process unavailable') from error

WORKER_TIMEOUT = 4.0        # front -> unit worker; must stay below the 5 s front RPC the Foundation allows

class _Channel:
    """Sequence-numbered request/reply over a pipe. A reply that arrives after its caller gave up is discarded,
    never served to a later request."""
    def __init__(self, conn):
        self.conn = conn
        self.seq = 0

    def call(self, kind, value=None, timeout=2):
        self.seq += 1
        seq = self.seq
        try:
            self.conn.send((seq,kind,value))
            deadline = time.monotonic()+timeout
            while True:
                left = deadline-time.monotonic()
                if left <= 0 or not self.conn.poll(left):
                    raise TimeoutError('foundation process timeout')
                got,reply = self.conn.recv()
                if got == seq:
                    return reply
        except (EOFError,BrokenPipeError,ConnectionResetError) as error:
            raise OSError('foundation process unavailable') from error

def _journal(path, budget, mode):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    anchor = '0'*64
    size = 0
    if path.exists():
        with path.open('rb') as prior:
            for line in prior:
                size += len(line)
                row = json.loads(line)
                digest = row.pop('hash')
                if row['previous'] != anchor or hashlib.sha256(canonical(row)).hexdigest() != digest:
                    raise ValueError('journal verification failed')
                anchor = digest
    fd = os.open(path,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        directory = os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        while True:
            kind,data = yield
            row = {'previous':anchor,'kind':kind,**data,'operating_mode':mode}
            digest = hashlib.sha256(canonical(row)).hexdigest()
            line = canonical({**row,'hash':digest})+b'\n'
            if size+len(line)>budget:
                raise OSError('journal quota')
            pending = memoryview(line)
            while pending:
                count = os.write(fd,pending)
                if not count:
                    raise OSError('incomplete journal write')
                pending = pending[count:]
            os.fsync(fd)
            anchor = digest
            size += len(line)
    finally:
        os.close(fd)

_CHILD_MODE = None       # set only inside an audit process, by _journal_main, before the journal opens; never in the parent

def _journal_main(conn, path, budget, mode):
    """Process target of an audit journal: hold the mode for this process, then run the journal (which refuses a bad one). The mode reaches
    _journal_process through a process-local name so that its call shape (conn, path, budget) is the one earlier controls patch."""
    global _CHILD_MODE
    _CHILD_MODE = mode                                    # checked by _journal_process, before anything is opened
    return _journal_process(conn, path, budget)

def _journal_process(conn, path, budget):
    mode = check_operating_mode(_CHILD_MODE)              # called without a mode set (None) it refuses, writing nothing
    with conn:
        try:
            journal = _journal(Path(path),budget,mode)
            next(journal)
            while True:
                item = conn.recv()
                journal.send(item)
                conn.send(True)
        except (OSError,ValueError,EOFError):
            return

def _worker(conn, budget):
    with conn:
        resource.setrlimit(resource.RLIMIT_AS,(budget,budget))
        try:
            while True:
                conn.recv()
                conn.send('DENY')
        except (OSError,EOFError):
            return

def _unit_worker(conn, budget, unit, factory, mode, clock=None):
    check_operating_mode(mode)
    from .host import Host                       # imported here so the deny-only topology needs no Runtime
    with conn:
        resource.setrlimit(resource.RLIMIT_AS,(budget,budget))
        host = Host(unit,factory,mode=mode,clock_ms=clock)
        try:
            while True:
                seq,kind,value = conn.recv()
                if kind == 'op':
                    reply = host.handle(value)
                elif kind == 'health':
                    reply = 'HEALTH',host.parked
                else:
                    reply = 'DENY',None
                conn.send((seq,reply))
        except (OSError,EOFError):
            return

def _front(conn, config, audit, workers, lookup, clock, hosted=False):
    channels = {name:_Channel(pipe) for name,pipe in workers.items()} if hosted else None

    def dispatch(unit, operation):
        if operation == 'readiness':
            _rpc(lookup,'health')
            for name,worker in workers.items():
                if hosted:
                    state,parked = channels[name].call('health')
                    if parked is not None:
                        raise OSError('unit parked')
                else:
                    _rpc(worker,'health')
        else:
            if hosted:
                channels[unit].call('deny',operation)
            else:
                _rpc(workers[unit],operation)
            if operation == 'reconcile':
                _rpc(lookup,'no deferred lookup implemented',config['limits']['lookup_ms']/1000)

    def execute(unit, request):
        kind,value = channels[unit].call('op',request,WORKER_TIMEOUT)
        if kind != 'RESULT':
            # PARKED or ERROR: one audit row names the unit, the state and the exception class (never its text).
            # A failed row write does not change the answer: the request fails either way (F-G1-02).
            try:
                write('HOST_FAULT',{'unit_id':unit,'state':kind,'error_class':str(value)[:128]})
            except OSError:
                pass
            raise OSError(kind)
        return value

    def write(kind,data):
        _rpc(audit,(kind,data))

    # The front never takes the final expiry sample: the Foundation takes it after the caller-side audit (R-49).
    gate = Gate(config,clock_ms=clock,dispatch=dispatch,audit=write,execute=execute if hosted else None,
                release_check=False)
    with conn:
        try:
            while True:
                method,target,headers,body,principal = conn.recv()
                conn.send(gate.request_ex(method,target,headers,body,principal=principal))
        except (OSError,EOFError):
            return

class Foundation(ModeHeld):
    """Run the topology. Without a host factory no unit store is opened and no provider is invoked (build 258);
    with one, each unit's worker hosts that unit's Runtime (build 260)."""
    def __init__(self,config,*,clock_ms=None,host_factory=None):
        self._operating_mode = check_operating_mode(config.get('operating_mode',MISSING)) if isinstance(config,dict) else check_operating_mode(MISSING)
        check_principal_names(config.get('principals'))          # the reserved retirement principal is never a caller (O2)
        self.config = config
        self.clock_ms = clock_ms
        self.host_factory = host_factory
        self.ctx = multiprocessing.get_context('fork')
        self.processes = {}
        self.pipes = {}
        self.queue = threading.BoundedSemaphore(config['limits']['global_queue'])
        self.serial = threading.Lock()
        self.caller_serial = threading.Lock()

    def _start(self,name,target,*args):
        left,right = self.ctx.Pipe()
        process = self.ctx.Process(name=f'gate:{name}',target=target,args=(right,*args),daemon=True)
        process.start()
        right.close()
        self.processes[name] = process
        self.pipes[name] = left
        return left

    def __enter__(self):
        try:
            root = Path(self.config['audit']['directory'])
            limits = self.config['limits']
            budget = limits['audit_budget_bytes']//2
            audit = self._start('audit',_journal_main,root/'front.jsonl',budget,self.operating_mode)
            self._start('caller',_journal_main,root/'caller.jsonl',budget,self.operating_mode)
            hosted = self.host_factory is not None
            workers = {unit['unit_id']:(self._start('worker:'+unit['unit_id'],_unit_worker,
                                                    limits['worker_memory_bytes'],unit,self.host_factory,self.operating_mode,self.clock_ms)
                                        if hosted else
                                        self._start('worker:'+unit['unit_id'],_worker,limits['worker_memory_bytes']))
                       for unit in self.config['units']}
            lookup = self._start('lookup',_worker,limits['worker_memory_bytes'])
            self._start('front',_front,self.config,audit,workers,lookup,self.clock_ms,hosted)
            return self
        except BaseException:
            self.__exit__()
            raise

    def _route_class(self,target):
        """Outcome class for a failure whose reach is unknown (a dead or stuck front): by route for a wired route
        of a hosting Foundation, DENIED otherwise (nothing can have entered a deny-only route)."""
        if self.host_factory is None or type(target) is not str:
            return 'DENIED'
        try:
            match = UNIT_ROUTE.fullmatch(urlsplit(target).path)
        except ValueError:
            return 'DENIED'
        if match is None or match.group(2) not in Gate.WIRED_ROUTES:
            return 'DENIED'
        return failure_outcome(match.group(2))

    def _final_sample_expired(self,deadline):
        try:
            sample = self.clock_ms() if self.clock_ms is not None else time.time_ns()//1_000_000
            return not (type(sample) in (int,float) and math.isfinite(sample) and sample/1000.0 < deadline)
        except Exception:
            return True

    def request(self,method,target,headers,body,*,principal):
        if not self.queue.acquire(blocking=False):
            return response('OVERLOADED',operating_mode=self.wire_mode)
        try:
            trace = uuid.uuid4().hex
            with self.caller_serial:
                try:
                    _rpc(self.pipes['caller'],('ATTEMPT',{'request_id':trace}))
                except OSError:
                    return response('AUDIT_UNAVAILABLE',trace,operating_mode=self.wire_mode)
            reached = False
            deadline = None
            with self.serial:
                try:
                    if any(type(x) is not str for x in (method,target,principal)):
                        raise BoundaryError('INVALID_INPUT')
                    Gate._headers(headers)
                    if type(body) is not bytes:
                        body = snapshot(body,self.config['limits'])
                    if not self.processes['front'].is_alive():
                        raise OSError('front unavailable')
                    reply = _rpc(self.pipes['front'],(method,target,headers,body,principal),5)
                    if type(reply) is not tuple or len(reply) != 4:
                        raise OSError('front reply malformed')
                    result = reply[:2]
                    reached,deadline = reply[2],reply[3]
                except BoundaryError as error:
                    result = response(str(error),trace,operating_mode=self.wire_mode)
                except TimeoutError:
                    self.kill('front')
                    result = response('INTERNAL_FAILURE',trace,outcome=self._route_class(target),operating_mode=self.wire_mode)
                    reached = result[1]['outcome'] != 'DENIED'
                except OSError:
                    result = response('INTERNAL_FAILURE',trace,outcome=self._route_class(target),operating_mode=self.wire_mode)
                    reached = result[1]['outcome'] != 'DENIED'
            reach_class = self._route_class(target) if reached else 'DENIED'
            with self.caller_serial:
                try:
                    _rpc(self.pipes['caller'],('RESULT',{'request_id':trace,'front_request_id':result[1]['request_id'],
                                                       'outcome':result[1]['outcome'],'code':result[1].get('code')}))
                except OSError:
                    return response('AUDIT_UNAVAILABLE',trace,outcome=reach_class,operating_mode=self.wire_mode)
            if deadline is not None and self._final_sample_expired(deadline):
                # The release is about to leave but its deadline is not met: it does not leave (R-49).
                rid = result[1]['request_id']
                result = response('OUTCOME_UNKNOWN',rid,outcome='INDETERMINATE',operating_mode=self.wire_mode)
                with self.caller_serial:
                    try:
                        _rpc(self.pipes['caller'],('RELEASE_SUPPRESSED',{'request_id':rid}))
                    except OSError:
                        return response('AUDIT_UNAVAILABLE',trace,outcome='INDETERMINATE',operating_mode=self.wire_mode)
            return result
        finally:
            self.queue.release()

    def kill(self,name):
        process = self.processes[name]
        if process.is_alive():
            process.kill()
        process.join(3)
        if process.is_alive():
            raise TimeoutError('process failed to exit')

    def __exit__(self,*_):
        for name in reversed(self.processes):
            self.kill(name)
        for pipe in self.pipes.values():
            pipe.close()
