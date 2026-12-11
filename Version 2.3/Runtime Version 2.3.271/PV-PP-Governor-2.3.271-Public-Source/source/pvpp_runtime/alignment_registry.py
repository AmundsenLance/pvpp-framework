"""Locally pinned protocol/catalogue associations; no liveness or authority grant."""
from .alignment_binding import (bind_candidate_evidence,_snapshot_request,_need,
                                _record,_id,_hex,_ReadOnlyStore,BindingRefused)
from .trace import sha,canonical

class RegistryRefused(ValueError):
    """The pinned declaration and recorded registry cannot be bound."""

def _revision(value):
    _need(type(value) is int and value>0,'PROTOCOL_REVISION_INVALID')

def _hash(value):
    _need(_hex(value,64),'DECLARATION_HASH_INVALID')

def _bind(store_path,pin,registry,declaration,anchor):
    _record(anchor,['authority_id','protocol_id','protocol_revision','registry_id',
                    'registry_revision','declaration_sha256'],'ANCHOR_SHAPE')
    for k in ['authority_id','protocol_id','registry_id']:_id(anchor[k])
    _revision(anchor['protocol_revision']);_revision(anchor['registry_revision'])
    _hash(anchor['declaration_sha256'])
    _record(declaration,['authority_id','protocol_id','protocol_revision','rule',
             'unit_id','registry_sha256','classes','bindings'],'DECLARATION_SHAPE')
    for k in ['authority_id','protocol_id','unit_id']:_id(declaration[k])
    _revision(declaration['protocol_revision'])
    _hash(declaration['registry_sha256'])
    _need(sha(declaration)==anchor['declaration_sha256'],'DECLARATION_NOT_PINNED')
    _need(all(declaration[k]==anchor[k] for k in ['authority_id','protocol_id','protocol_revision']),'AUTHORITY_SCOPE_MISMATCH')
    _need(declaration['rule']=='SAME_TERMS_SECURITY_CONDITIONS','PROTOCOL_RULE_UNSUPPORTED')
    _need(declaration['unit_id']==pin['unit_id'],'DECLARATION_SOURCE_MISMATCH')
    _need(registry['registry_id']==anchor['registry_id'] and registry['revision']==anchor['registry_revision'],'REGISTRY_SCOPE_MISMATCH')
    _need(declaration['registry_sha256']==sha(registry),'DECLARATION_REGISTRY_MISMATCH')
    _need(type(declaration['classes']) is list and type(declaration['bindings']) is list,'DECLARATION_ROWS')
    definitions={};bindings={}
    for definition in declaration['classes']:
        _record(definition,['class_id','terms_id','security_id','conditions_id'],'CLASS_DEFINITION_SHAPE')
        for value in definition.values():_id(value)
        cid=definition['class_id'];_need(cid not in definitions,'DUPLICATE_CLASS_DEFINITION')
        definitions[cid]=definition
    for binding in declaration['bindings']:
        _record(binding,['class_id','candidate_id','counterparty_id','pi_candidate_sha256','definition_sha256'],'CLASS_BINDING_SHAPE')
        _id(binding['class_id']);_id(binding['candidate_id'],True);_id(binding['counterparty_id'])
        _hash(binding['pi_candidate_sha256']);_hash(binding['definition_sha256'])
        cid=binding['class_id'];_need(cid not in bindings,'DUPLICATE_CLASS_BINDING')
        bindings[cid]=binding
    # The accepted interface validates the registry and replays its pinned cycle.
    # No changes or alternate interpretation of its qualification filter occur.
    evidence=bind_candidate_evidence(store_path,pin,registry)
    classes=set(evidence['candidates'])
    _need(set(definitions)==classes and set(bindings)==classes,'CATALOGUE_INVENTORY_MISMATCH')
    store=_ReadOnlyStore(store_path)
    try:
        # A separate read snapshot is needed to retrieve the exact Pi candidate.
        # Refuse intervening cycle changes, including an advance during replay.
        _need(store.last_index()==pin['cycle'],'SOURCE_ADVANCED_DURING_BIND')
        cycle=store.cycle(pin['cycle'])
        _need(sha(cycle)==pin['cycle_sha256'],'SOURCE_CHANGED_DURING_BIND')
        ref=evidence['stage_refs']['PI']['output']
        candidates={c['id']:c for c in store.blob(ref)['candidates']}
        result={}
        for cid in sorted(classes):
            binding=bindings[cid];definition=definitions[cid];row=evidence['candidates'][cid]
            _need(binding['candidate_id']==row['candidate_id'] and binding['counterparty_id']==row['counterparty_id'],'REGISTRATION_BINDING_MISMATCH')
            _need(binding['definition_sha256']==sha(definition),'CLASS_DEFINITION_MISMATCH')
            _need(binding['pi_candidate_sha256']==sha(candidates[binding['candidate_id']]),'PI_CANDIDATE_MISMATCH')
            result[cid]={'definition':definition,'binding':binding}
        out={'scope':'PINNED_PROTOCOL_REGISTRY_ONLY','source_evidence':evidence,
             'protocol':{k:declaration[k] for k in ['authority_id','protocol_id','protocol_revision','rule']},
             'class_bindings':result,'declaration_sha256':sha(declaration),'trusted_anchor_sha256':sha(anchor),
             'registry_sha256':sha(registry),
             'authority_basis':'CALLER_TRUSTED_DECLARATION_PIN_NOT_GOVERNED_AUTHORITY',
             'limits':'DECLARED_MEANINGS; NOT SEMANTIC_TRUTH, ISSUER_STANDING, COUNTERPART_BINDING, LIVENESS, COMPATIBILITY OR SELECTION'}
        out=canonical(out);out['export_sha256']=sha(out);return out
    finally:store.close()

def bind_protocol_registry(store_path,source_pin,registry,declaration,trusted_anchor):
    """Bind local candidate records to a caller-trusted exact protocol catalogue.

    The deployment must obtain trusted_anchor independently of untrusted
    declarations and select its current authorized revision. No signature,
    issuer standing/revocation, semantic truth, peer source or alignment is
    verified. All request types are exact built-ins and are snapshotted.
    """
    try:
        pin,reg,decl,anchor=(_snapshot_request(x) for x in
                           (source_pin,registry,declaration,trusted_anchor))
        return _bind(store_path,pin,reg,decl,anchor)
    except Exception as error:
        raise RegistryRefused(str(error) if isinstance(error,BindingRefused) else 'SOURCE_OR_DECLARATION_INVALID') from error
