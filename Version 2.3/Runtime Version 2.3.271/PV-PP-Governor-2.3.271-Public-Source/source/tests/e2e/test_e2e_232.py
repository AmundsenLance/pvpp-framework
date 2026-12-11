"""Build 232 OBJECTIVES: differential semantics, errors, mutation and read cost.

The frozen 231 implementation below is the differential reference. The read
count check verifies the eliminated repeated traversal, without a timing limit.
"""
import copy
import itertools
import random

from pvpp_runtime.core import common
from pvpp_runtime.core.common import strict, run_guarded
from pvpp_runtime.core.construction import objectives
from pvpp_runtime.core.types import Resp
from pvpp_runtime.decision import OPERATORS


def legacy(inp):
    inp = strict(inp, 'OBJECTIVES')
    act = [o['id'] for o in inp['objectives'] if o['active']]
    out = {}
    for c, brs in inp['resp'].items():
        cs = [o for o in act if all(b[o] == Resp.SUPPORTS.value for b in brs.values())]
        us = [o for o in act if all(b[o] in (Resp.SUPPORTS.value, Resp.UNRESOLVED.value) for b in brs.values())]
        out[c] = {'CS': cs, 'US': us}
    return out


def fixture():
    return {'objectives': [{'id': 'a', 'active': True}, {'id': 'b', 'active': True}],
            'resp': {'p': {'x': {'a': 'SUPPORTS', 'b': 'UNRESOLVED'},
                           'y': {'a': 'NEUTRAL', 'b': 'SUPPORTS'}}}}


def compare(inp):
    before = copy.deepcopy(inp)
    for audit in (False, True):
        common.AUDIT = [] if audit else None
        try:
            ref = run_guarded(legacy, copy.deepcopy(inp))
            ref_audit = copy.deepcopy(common.AUDIT)
            common.AUDIT = [] if audit else None
            got = run_guarded(objectives, inp)
            assert got == ref
            assert common.AUDIT == ref_audit
        finally:
            common.AUDIT = None
    assert inp == before


def test_all_response_combinations_and_active_masks():
    vocab = [v.value for v in Resp]
    for active in itertools.product((False, True), repeat=2):
        for values in itertools.product(vocab, repeat=4):
            inp = fixture()
            for o, a in zip(inp['objectives'], active): o['active'] = a
            for b, pair in zip(inp['resp']['p'].values(), (values[:2], values[2:])):
                b.update(zip(('a', 'b'), pair))
            compare(inp)


def test_random_multicandidate_multibranch_equivalence():
    rng = random.Random(232)
    for _ in range(150):
        ids = [str(i) for i in range(rng.randrange(8))]
        inp = {'objectives': [{'id': i, 'active': rng.choice([True, False])} for i in ids],
               'resp': {str(p): {str(b): {i: rng.choice(list(Resp)).value for i in ids}
                                 for b in range(rng.randrange(5))}
                        for p in range(rng.randrange(5))}}
        compare(inp)


def test_error_precedence_and_empty_cases():
    cases = [fixture(), {'objectives': [], 'resp': {}},
             {'objectives': [], 'resp': {'p': {'x': {'a': 'BOGUS'}}}}]
    for value in ('BOGUS', None, 2, [], {}):
        x = fixture(); x['resp']['p']['x']['a'] = value; cases.append(x)
    x = fixture(); del x['resp']['p']['x']['a']; cases.append(x)
    x = fixture(); del x['objectives'][0]['active']; cases.append(x)
    x = fixture(); del x['objectives'][0]['active']; x['resp']['p']['x']['a'] = 'BOGUS'; cases.append(x)
    for x in cases: compare(x)


def test_guarded_calls_observe_mutated_evidence():
    inp = fixture(); before = copy.deepcopy(inp)
    first = OPERATORS['OBJECTIVES'](inp)
    assert inp == before
    inp['resp']['p']['x']['a'] = 'SUPPORTS'
    inp['resp']['p']['y']['a'] = 'SUPPORTS'
    second = OPERATORS['OBJECTIVES'](inp)
    assert first != second and second['p']['CS'] == ['a']
    inp['resp']['p']['y']['a'] = 'BOGUS'
    assert OPERATORS['OBJECTIVES'](inp)['integrity']['stage'] == 'OBJECTIVES'


def test_branch_validation_once_per_candidate(monkeypatch):
    calls = []
    original = common.StrictRecord.values
    def counted(self):
        calls.append(self._path)
        return original(self)
    monkeypatch.setattr(common.StrictRecord, 'values', counted)
    objectives(fixture())
    assert calls == ['resp.p']
    inp = fixture()
    for o in inp['objectives']: o['active'] = False
    calls.clear(); objectives(inp)
    assert calls == []
