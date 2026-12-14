"""Regression coverage for finite paired outlet proposals and new-task defaults."""
import copy,itertools,unittest
from unittest.mock import patch
import fitting_catalog as fc
from fittings import fitting_layout_valid,check_topology
from network_planner import normalize
from network_baseline import new_task_defaults
from layout_search import proposal_key
from planner import validate
from test_mounted_tees import fixture

class AutomaticOutletTests(unittest.TestCase):
 def pair(self,mode='auto'):
  raw=fixture();raw['ports']=raw['ports'][1:]
  for port in raw['ports']:port['adapter']=mode
  p,c=normalize(raw);layout=dict(fittings=[],edges=[['B','C']],layout_method='direct',topology_source='test')
  return raw,p,c,layout

 def test_two_free_outlets_cover_every_finite_pair(self):
  _,p,c,layout=self.pair();rows=fc._adapter_layouts(layout,p['ports'],p,c)
  expected=set()
  options=[[f for k in ('union','elbow') for f in fc.mounted(port,c,k)]for port in p['ports']]
  for pair in itertools.product(*options):
   if fitting_layout_valid(list(pair),p):expected.add(tuple((f['kind'],f['orientation'])for f in pair))
  actual={tuple((f['kind'],f['orientation'])for f in row['fittings'])for row in rows}
  self.assertEqual(len(expected),25);self.assertEqual(actual,expected)
  for row in rows:check_topology(p,row['fittings'],row['edges'])

 def test_explicit_direct_and_required_still_limit_outlets(self):
  for mode,kinds,n in [('direct',{'union'},1),('required',{'elbow'},16)]:
   _,p,c,layout=self.pair(mode);rows=fc._adapter_layouts(layout,p['ports'],p,c)
   self.assertEqual(len(rows),n)
   self.assertEqual({f['kind']for row in rows for f in row['fittings']},kinds)

 def test_same_collapsed_layout_is_prepared_only_once_per_group(self):
  _,p,c,layout=self.pair();seen=set()
  # The physical collapse is covered independently by MountedTeeTests. Count
  # terminal enumeration to prove duplicates are rejected before costly work.
  with patch('mounted_tees.collapsed_layouts',return_value=iter([layout,layout])),patch.object(fc,'_adapter_layouts',return_value=[]) as create:
   fc.adapter_layouts(layout,p['ports'],p,c,seen_direct=seen)
   self.assertEqual(create.call_count,2) # original plus one unique collapse
  with patch('mounted_tees.collapsed_layouts',return_value=iter([layout])),patch.object(fc,'_adapter_layouts',return_value=[]) as create:
   fc.adapter_layouts(layout,p['ports'],p,c,seen_direct=seen)
   self.assertEqual(create.call_count,1)
  with patch('mounted_tees.collapsed_layouts',return_value=iter([layout])),patch.object(fc,'_adapter_layouts',return_value=[]) as create:
   fc.adapter_layouts(layout,p['ports'],p,c,seen_direct=set())
   self.assertEqual(create.call_count,2)

 def test_manufacturer_child_quality_can_outrank_better_parent(self):
  _,p,_,_=self.pair()
  a=dict(parent_rank=(0,1.),predicted_cost=3.,proxy=100.,signature='a',action='joint_pose')
  b=dict(parent_rank=(0,2.),predicted_cost=.5,proxy=100.,signature='b',action='change_port_adapter')
  self.assertLess(proposal_key(b,p),proposal_key(a,p))
  legacy={**p,'fitting_catalog':None,'algorithm':'eit_star'}
  self.assertLess(proposal_key(a,legacy),proposal_key(b,legacy))

 def test_new_task_gap_and_automatic_mounts_do_not_mutate_saved_input(self):
  old=fixture();original=copy.deepcopy(old);new=new_task_defaults(old)
  self.assertEqual(old,original);self.assertEqual(new['clearance_mm'],1)
  self.assertTrue(all(p['adapter']=='auto' for p in new['ports']))
  self.assertEqual(normalize(old)[0]['clearance_mm'],2)
  new['ports'][0]['adapter']='required';new['ports'][1]['scan_contact_mode']='existing_fitting';new['ports'][1]['adapter']='direct'
  preserved=new_task_defaults(new)
  self.assertEqual(preserved['ports'][0]['adapter'],'required');self.assertEqual(preserved['ports'][1]['adapter'],'direct')
  explicit={**old,'connections':[['B','C']]}
  self.assertEqual(new_task_defaults(explicit)['ports'],old['ports'])
  locked={**old,'locked_fittings':[{'id':'fixed'}]}
  self.assertEqual(new_task_defaults(locked)['ports'],old['ports'])

 def test_restored_recommendations_use_new_gap_without_rewriting_frozen_table(self):
  from network_baseline import descriptor,SELECTED
  before=copy.deepcopy(SELECTED);d=descriptor()
  self.assertEqual(d['defaults']['clearance_mm'],1)
  self.assertTrue(all(v['settings']['clearance_mm']==1 for row in d['recommendations'].values() for v in row.get('by_style',{}).values()))
  self.assertEqual(SELECTED,before)

 def test_missing_gap_defaults_to_one_but_zero_and_explicit_values_survive(self):
  raw,_,_,_=self.pair();raw.pop('clearance_mm')
  self.assertEqual(normalize(raw)[0]['clearance_mm'],1)
  single=dict(start=[0,0,0],end=[300,0,0],start_direction=[1,0,0],end_direction=[1,0,0])
  self.assertEqual(validate(single)['clearance_mm'],1)
  for value in (0,2,6):
   self.assertEqual(normalize({**raw,'clearance_mm':value})[0]['clearance_mm'],value)
   self.assertEqual(validate({**single,'clearance_mm':value})['clearance_mm'],value)

if __name__=='__main__':unittest.main()
