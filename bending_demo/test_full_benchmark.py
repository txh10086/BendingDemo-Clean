import unittest
from pathlib import Path
from run_full_benchmarks import make_protocol,requests,PROCESS,normalized
from run_complex_benchmarks import geometric_identity
from full_benchmark_view import state
from algorithms import catalog

class FullCatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.protocol=make_protocol();cls.plan=list(requests(cls.protocol))
    def test_catalogue_accounts_for_every_entry(self):
        p=self.protocol;self.assertEqual(len(p['entries']),53);self.assertEqual(len(p['cases']),43)
        aliases=[x for c in p['cases'] for x in c['aliases']]
        self.assertEqual(sorted(aliases),sorted(e['id'] for e in p['entries']))
        self.assertEqual(len(set(aliases)),53)
    def test_uniform_inputs_do_not_depend_on_algorithm(self):
        groups={}
        for r in self.plan:
            if r['cohort']!='uniform':continue
            self.assertEqual({k:r['task'][k] for k in PROCESS},PROCESS)
            identity=geometric_identity(normalized(r['task'],r['mode']))
            groups.setdefault(r['case_id'],set()).add(identity)
        self.assertEqual(len(groups),43);self.assertTrue(all(len(v)==1 for v in groups.values()))
    def test_all_algorithms_and_native_presets_present(self):
        self.assertEqual(sum(r['cohort']=='uniform' for r in self.plan),43*len(catalog()))
        self.assertEqual(sum(r['cohort']=='native' for r in self.plan),53)
        for c in self.protocol['cases']:
            self.assertEqual(len({r['task']['algorithm'] for r in self.plan if r['cohort']=='uniform' and r['case_id']==c['id']}),len(catalog()))
    def test_blocked_cases_have_separate_expectation(self):
        negative=[r for r in self.plan if r['negative']]
        self.assertEqual(len(negative),2*(len(catalog())+1))
        self.assertEqual({r['case_id'] for r in negative},{'S06','N07'})
    def test_native_radius_not_silently_replaced(self):
        lookup={r['entry_id']:r for r in self.plan if r['cohort']=='native'}
        self.assertEqual(lookup['single_07']['task']['radius_mm'],30)
        self.assertEqual(lookup['single_16']['task']['radius_mm'],30)
        self.assertEqual(lookup['network_01']['task']['radius_mm'],25)
        self.assertEqual(lookup['network_13']['task']['radius_mm'],5)
    def test_native_requests_preserve_effective_presets(self):
        entries={entry['id']:entry for entry in self.protocol['entries']}
        for request in self.plan:
            if request['cohort']!='native':continue
            entry=entries[request['entry_id']]
            self.assertEqual(normalized(request['task'],request['mode']),
                             normalized(entry['native_task'],entry['mode']))
    def test_failure_labels_do_not_call_blocked_a_normal_failure(self):
        self.assertEqual(state(dict(status='NO_VALID_CANDIDATE',negative=True,success=False)),'封堵：无有效路线')
        self.assertEqual(state(dict(status='NO_VALID_CANDIDATE',negative=False,success=False)),'未找到完整解')
        self.assertEqual(state(dict(status='EXECUTION_ERROR',negative=True,success=False)),'执行异常')
if __name__=='__main__':unittest.main(verbosity=2)
