"""Descriptive Layer4A v1.10 sections3/4 over application-asserted live sets.

This function does not derive live sets, verify real evidence, run unit cycles,
select policies, authorize effects, or qualify full multi-agent deployment.
The request shape and two bounded protocols are runtime API contracts.
"""
from fractions import Fraction
import unicodedata
from .core.schema import as_num

class _Invalid(Exception):
    def __init__(self,kind,field):
        self.kind,self.field=kind,field

def _bad(kind,field):raise _Invalid(kind,field)

def _record(value,keys,path):
    if not isinstance(value,dict):_bad('INVALID_FIELD_TYPE',path)
    missing=sorted(set(keys)-value.keys())
    if missing:_bad('MISSING_REQUIRED_INPUT',path+'.'+missing[0] if path else missing[0])
    extra=set(value)-set(keys)
    if extra:_bad('EXTRA_FIELD',path)
    return value

def _no_format(identifiers,path):
    # RR-248-R1: refuse Unicode format characters; never normalize identifiers.
    if any(isinstance(value,str) and any(unicodedata.category(c)=='Cf' for c in value) for value in identifiers):
        _bad('INVALID_FIELD_TYPE',path)

def _labels(value,path):
    if not isinstance(value,list) or any(not isinstance(x,str) or not x.strip() or x!=x.strip() for x in value):_bad('INVALID_FIELD_TYPE',path)
    _no_format(value,path)
    if len(set(value))!=len(value):_bad('DUPLICATE_LIVE_CLASS',path)
    return set(value)

def _evaluate(request):
    x=_record(request,['protocol','relationships'],'')
    p=_record(x['protocol'],['declared','tau_c','rule'],'protocol')
    if not isinstance(p['declared'],bool):_bad('INVALID_FIELD_TYPE','protocol.declared')
    tau=as_num(p['tau_c'])
    if tau is None:_bad('INVALID_FIELD_TYPE','protocol.tau_c')
    if not 0<=tau<=1:_bad('TAU_OUT_OF_RANGE','protocol.tau_c')
    if p['rule'] not in ('DECLARED_VALUES','SAME_TERMS_SECURITY_CONDITIONS'):_bad('UNKNOWN_PROTOCOL_RULE','protocol.rule')
    if not isinstance(x['relationships'],list):_bad('INVALID_FIELD_TYPE','relationships')
    seen=set();align={};common={};used={}
    for index,item in enumerate(x['relationships']):
        where=f'relationships[{index}]'
        b=_record(item,['pair','live_ij','live_ji','compat','representations'],where)
        name=b['pair']
        if not isinstance(name,str):_bad('INVALID_RELATIONSHIP_ID',where+'.pair')
        _no_format([name],where+'.pair')
        units=name.split('-')
        if len(units)!=2 or any(not v.strip() or v!=v.strip() for v in units) or units[0]==units[1]:_bad('INVALID_RELATIONSHIP_ID',where+'.pair')
        identity=frozenset(units)
        if identity in seen:_bad('DUPLICATE_RELATIONSHIP',where+'.pair')
        seen.add(identity)
        live_i=_labels(b['live_ij'],where+'.live_ij');live_j=_labels(b['live_ji'],where+'.live_ji')
        shared=live_i&live_j
        compat=b['compat'];reps=b['representations']
        if not isinstance(compat,dict):_bad('INVALID_FIELD_TYPE',where+'.compat')
        _no_format(compat,where+'.compat')
        if any(not isinstance(k,str) or k not in shared for k in compat):_bad('UNEXPECTED_COMPATIBILITY_CLASS',where+'.compat')
        if any(v not in ('TRUE','FALSE','UNRESOLVED') for v in compat.values()):_bad('INVALID_COMPATIBILITY',where+'.compat')
        if not isinstance(reps,dict):_bad('INVALID_FIELD_TYPE',where+'.representations')
        _no_format(reps,where+'.representations')
        for unit,classes in reps.items():
            if unit not in units or not isinstance(classes,dict):_bad('INVALID_FIELD_TYPE',where+'.representations')
            _no_format(classes,where+'.representations')
            _no_format(classes.values(),where+'.representations')
            if any(not isinstance(k,str) or k not in live_i|live_j or not isinstance(v,str) or not v.strip() or v!=v.strip() for k,v in classes.items()):_bad('INVALID_FIELD_TYPE',where+'.representations')
        effective={}
        for cls in sorted(shared):
            value='UNRESOLVED'
            if p['declared']:
                value=compat.get(cls,'UNRESOLVED')
                if p['rule']=='SAME_TERMS_SECURITY_CONDITIONS':
                    a=reps.get(units[0],{}).get(cls);b_rep=reps.get(units[1],{}).get(cls)
                    if a is None or b_rep is None:value='FALSE' if value=='FALSE' else 'UNRESOLVED'
                    elif a!=b_rep:
                        if value=='TRUE':_bad('CONTRADICTORY_COMPATIBILITY',where+'.compat.'+cls)
                        value='FALSE'
                    # Equal representations do not prove expectations/confidence or constraints/commitments.
                    # Only a supplied full-condition attestation can resolve the remaining conditions.
            effective[cls]=value
        state='ALIGNED' if 'TRUE' in effective.values() else ('UNRESOLVED' if 'UNRESOLVED' in effective.values() else 'NOT_ALIGNED')
        align[name]=state;common[name]=sorted(shared);used[name]=effective
    n=len(align);na=sum(v=='ALIGNED' for v in align.values());nn=sum(v=='NOT_ALIGNED' for v in align.values());nu=n-na-nn
    if n:
        lo=Fraction(na,n);hi=Fraction(na+nu,n);coverage=Fraction(na+nn,n)
        threshold='MET' if lo>=tau else ('NOT_MET' if hi<tau else 'UNRESOLVED')
    else:lo=hi=coverage=threshold='NOT_APPLICABLE'
    return {'align':dict(sorted(align.items())),'common':dict(sorted(common.items())),'compat_used':dict(sorted(used.items())),
            'A_lo':lo,'A_hi':hi,'coverage':coverage,
            'resolved_fraction':Fraction(na,na+nn) if na+nn else 'NOT_REPORTED','threshold':threshold,
            'counts':{'relationships':n,'aligned':na,'not_aligned':nn,'unresolved':nu},'scope':'DESCRIPTIVE_ONLY'}

def evaluate_alignment(request:dict)->dict:
    """Evaluate asserted structural alignment; invalid requests return integrity only.

    Live classes and compatibility attestations are caller assertions. This API
    does not validate their provenance or that unit-cycle qualification occurred.
    Numeric output uses exact Fraction values. Use pvpp_runtime.trace.dumps for
    canonical rational serialization. No output feeds the decision pipeline.
    """
    try:return _evaluate(request)
    except _Invalid as e:
        return {'integrity':{'stage':'L4A','subtype':'MISSING_REQUIRED_INPUT' if e.kind=='MISSING_REQUIRED_INPUT' else 'CORRUPT','kind':e.kind,'field':e.field}}
