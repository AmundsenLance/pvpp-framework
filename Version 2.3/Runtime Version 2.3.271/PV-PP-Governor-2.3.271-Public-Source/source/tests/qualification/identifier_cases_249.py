"""Explicit RR-248-R1 inputs; NFC/NFD case is an out-of-contract diagnostic."""
from copy import deepcopy
CF_CHARS=['\u200b','\ufeff','\u200d','\u2060']
def base():
 return {'protocol':{'declared':True,'tau_c':'1/2','rule':'SAME_TERMS_SECURITY_CONDITIONS'},'relationships':[{'pair':'a-b','live_ij':['x'],'live_ji':['x'],'compat':{},'representations':{'a':{'x':'SECURED'},'b':{'x':'SECURED'}}}]}
def insert(text,c,position):
 return c+text if position=='leading' else (text+c if position=='trailing' else text[:1]+c+text[1:])
def cf_case(c,target,position='middle'):
 x=base();b=x['relationships'][0]
 if target in ['live_ij','live_ji']:b[target]=[insert('x',c,position)]
 elif target in ['representation_a','representation_b']:b['representations'][target[-1]]['x']=insert('SECURED',c,position)
 elif target in ['pair_a','pair_b']:
  unit=target[-1];new=insert(unit,c,position);b['pair']=new+'-b' if unit=='a' else 'a-'+new
  b['representations'][new]=b['representations'].pop(unit)
 elif target=='compat_key':b['compat']={insert('x',c,position):'FALSE'}
 elif target=='representation_class_key':b['representations']['a']={insert('x',c,position):'SECURED'}
 elif target=='representation_unit_key':b['representations'][insert('a',c,position)]=b['representations'].pop('a')
 else:raise ValueError(target)
 return x
def control(name):
 x=base();b=x['relationships'][0];expected='UNRESOLVED'
 if name=='case_exact':b['representations']['b']['x']='secured';expected='NOT_ALIGNED'
 if name=='inner_space':
  b['representations']={'a':{'x':'SEC URED'},'b':{'x':'SEC URED'}};b['compat']={'x':'TRUE'};expected='ALIGNED'
 if name=='nfc':
  b['live_ij']=b['live_ji']=['café'];b['compat']={'café':'TRUE'};b['representations']={'a':{'café':'SECURED'},'b':{'café':'SECURED'}};expected='ALIGNED'
 if name=='nfd_diagnostic':
  b['live_ij']=['é'];b['live_ji']=['e\u0301'];b['representations']={};expected='NOT_ALIGNED'
 if name=='undeclared':x['protocol']['declared']=False;b['compat']={'x':'TRUE'}
 return x,expected
CONTROLS=['unchanged','case_exact','inner_space','nfc','nfd_diagnostic','undeclared']
