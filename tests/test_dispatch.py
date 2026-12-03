from massmatch.desk import principal
from massmatch.primitives import Problem
from massmatch.weight_dispatch.allocate import allocate
from massmatch.weight_dispatch.contracts import OrderClaim
from tests import Workspace


def stub_claim(request, rush, keys, position):
    candidates = tuple(
        type('Hit', (), {'row': {'key': key}})() for key in keys
    )
    decisions = tuple(
        type('Decision', (), {
            'hit': hit,
            'details': {'tolerance_margin_mg': f'0.0{index}'},
            'reason': 'CERTIFIED',
        })()
        for index, hit in enumerate(candidates, 1)
    )
    return OrderClaim(request, rush, position, decisions)


class TestAllocationEngine(Workspace):
    def test_service_order_is_urgency_then_scarcity_then_position(self):
        claims = [
            stub_claim('normal-many', False, ('a', 'b', 'c'), 0),
            stub_claim('rush-many', True, ('a', 'b'), 1),
            stub_claim('rush-scarce', True, ('a',), 2),
            stub_claim('normal-scarce', False, ('a',), 3),
        ]
        plan = allocate(claims)
        issued = {item.request: item.key for item in plan.assignments}
        # The most urgent, least flexible order wins the single shared weight.
        self.assertEqual(issued['rush-scarce'], 'a')
        # The other rush order falls back to its next candidate.
        self.assertEqual(issued['rush-many'], 'b')
        # The normal order with the deep pool still gets matched.
        self.assertEqual(issued['normal-many'], 'c')
        # The normal order whose only candidate was taken stays unassigned.
        self.assertEqual(plan.unassigned, ('normal-scarce',))
        # The returned assignment list keeps the original batch order.
        self.assertEqual([item.request for item in plan.assignments],
                         ['normal-many', 'rush-many', 'rush-scarce'])

    def test_each_weight_is_issued_once_with_fallback_through_the_pool(self):
        claims = [
            stub_claim('first', False, ('shared', 'private-1'), 0),
            stub_claim('second', False, ('shared', 'private-2'), 1),
        ]
        plan = allocate(claims)
        issued = {item.request: item.key for item in plan.assignments}
        self.assertEqual(issued, {'first': 'shared', 'second': 'private-2'})
        self.assertEqual(plan.summary['weights_issued'], 2)
        self.assertEqual(plan.conflicts[0]['held_by'], 'first')
        self.assertEqual(plan.conflicts[0]['weight'], 'shared')

    def test_order_without_candidates_is_reported_unassigned(self):
        plan = allocate([stub_claim('empty', True, (), 0),
                         stub_claim('filled', False, ('a',), 1)])
        self.assertEqual(plan.unassigned, ('empty',))
        self.assertEqual(plan.assignments[0].key, 'a')
        self.assertEqual(plan.summary, {'orders': 2, 'assigned': 1, 'unassigned': 1,
                                        'rush_orders': 1, 'rush_assigned': 0,
                                        'weights_issued': 1, 'conflicts': 0})


class TestDispatch(Workspace):
    def install_weights(self, rows):
        self.desk.stage({'batch': 'custom-shipment', 'rows': rows})
        return self.desk.release({'batch': 'custom-shipment', 'expected': 0,
                                  'aliases': self.case['aliases'], 'at': self.at})

    def weight(self, key, bias, uncertainty, *, material='inox', grade='F1', cert_end=None):
        return {
            'key': key, 'revision': 1, 'label': f'不锈钢砝码 {key}',
            'body': '砝码 10克 抛光不锈钢 镜面码', 'market': 'station', 'group': 'north',
            'opens': self.at - 3600, 'closes': self.at + 30000,
            'audience': ['reader', 'reviewer'], 'tags': ['不锈钢砝码'],
            'fields': {'nominal_mg': 10000, 'grade': grade, 'material': material,
                       'bias_mg': bias, 'uncertainty_mg': uncertainty,
                       'cert_end': self.at + 7200 if cert_end is None else cert_end},
        }

    def order(self, request, *, rush=False, materials=None, limit=6):
        facts = {**self.case['normal']['facts']}
        if materials is not None:
            facts['materials'] = materials
        return {'at': self.at, 'query': '配 镜面码', 'request': request,
                'limit': limit, 'facts': facts, 'rush': rush}

    def batch(self, *orders):
        return self.desk.lookup_many({'queries': list(orders)}, self.reader)

    def assignment_by_request(self, result):
        return {item['request']: item for item in result['allocation']['assignments']}

    def test_rush_order_receives_largest_margin_front_candidate(self):
        # An urgent order placed second still claims the top-margin front candidate.
        self.install_weights([self.weight('w-tight', 0.01, 0.01),
                              self.weight('w-mid', 0.05, 0.03)])
        result = self.batch(self.order('normal-first'), self.order('rush-second', rush=True))
        given = self.assignment_by_request(result)
        self.assertEqual(given['rush-second']['weight'], 'w-tight')
        self.assertEqual(given['rush-second']['candidate_rank'], 1)
        self.assertEqual(given['normal-first']['weight'], 'w-mid')
        self.assertGreater(float(given['rush-second']['tolerance_margin_mg']),
                           float(given['normal-first']['tolerance_margin_mg']))
        self.assertEqual(result['allocation']['summary']['rush_assigned'], 1)

    def test_a_weight_is_signed_to_only_one_order(self):
        # Three orders contend for two weights; the third stays unassigned.
        self.install_weights([self.weight('w1', 0.01, 0.01), self.weight('w2', 0.05, 0.03)])
        result = self.batch(self.order('o1'), self.order('o2'), self.order('o3'))
        issued = [item['weight'] for item in result['allocation']['assignments']]
        self.assertEqual(sorted(issued), ['w1', 'w2'])
        self.assertEqual(len(issued), len(set(issued)))
        self.assertEqual(result['allocation']['unassigned_requests'], ['o3'])
        self.assertTrue(result['allocation']['contested_weights'])
        contest = result['allocation']['contested_weights'][0]
        self.assertEqual(set(contest), {'request', 'weight', 'held_by', 'candidate_rank'})
        summary = result['allocation']['summary']
        self.assertEqual((summary['orders'], summary['assigned'],
                          summary['unassigned'], summary['weights_issued']), (3, 2, 1, 2))

    def test_choice_poor_normal_order_is_still_matched(self):
        # The brass-only order has a single compliant candidate while the other can
        # use every weight. Scarcity must reserve the sole brass weight for it.
        self.install_weights([
            self.weight('inox-a', 0.01, 0.01),
            self.weight('inox-b', 0.05, 0.03),
            self.weight('brass-only', 0.005, 0.005, material='brass', grade='F2'),
        ])
        result = self.batch(
            self.order('rich-pool', materials=['inox', 'brass']),
            self.order('scarce-pool', materials=['brass']),
        )
        given = self.assignment_by_request(result)
        self.assertEqual(given['scarce-pool']['weight'], 'brass-only')
        self.assertEqual(given['rich-pool']['weight'], 'inox-a')
        self.assertEqual(result['allocation']['summary']['unassigned'], 0)

    def test_expired_or_out_of_tolerance_candidates_are_never_issued(self):
        self.install_weights([
            self.weight('good-1', 0.01, 0.01),
            self.weight('good-2', 0.05, 0.03),
            self.weight('expired', 0.01, 0.01, cert_end=self.at - 10),
            self.weight('over-tolerance', 0.19, 0.10),
        ])
        result = self.batch(*(self.order(f'demand-{n}') for n in range(4)))
        issued = {item['weight'] for item in result['allocation']['assignments']}
        self.assertTrue(issued <= {'good-1', 'good-2'})
        self.assertEqual(len(issued), 2)
        self.assertEqual(result['allocation']['unassigned_requests'], ['demand-2', 'demand-3'])
        filters = {}
        for decision in result['decisions']:
            filters.update(decision['filters'])
        self.assertIn('CERTIFICATE_OR_MATERIAL_INELIGIBLE', filters)
        self.assertIn('TOLERANCE_UNPROVEN', filters)

    def test_back_row_compliant_candidates_join_dispatch_beyond_display_limit(self):
        # limit=2 renders only two rows, yet the third and fourth compliant weights
        # must remain in the recall pool and be signed to the later orders.
        self.install_weights([
            self.weight('w1', 0.01, 0.01), self.weight('w2', 0.05, 0.03),
            self.weight('w3', 0.08, 0.04), self.weight('w4', 0.09, 0.05),
        ])
        result = self.batch(*(self.order(f'order-{n}', limit=2) for n in range(1, 5)))
        for receipt in result['decisions']:
            self.assertEqual(receipt['metrics']['eligible'], 4)
            self.assertEqual(receipt['metrics']['rendered'], 2)
        ranks = sorted(item['candidate_rank'] for item in result['allocation']['assignments'])
        self.assertEqual(ranks, [1, 2, 3, 4])
        self.assertEqual(result['allocation']['summary']['assigned'], 4)

    def test_receipts_and_status_keep_accounts_of_actual_assignments(self):
        self.install_weights([self.weight('w1', 0.01, 0.01), self.weight('w2', 0.05, 0.03)])
        result = self.batch(self.order('a'), self.order('b'), self.order('c'))
        for receipt in result['decisions']:
            self.assertIn('allocation', receipt)
        unassigned_receipt = next(d for d in result['decisions'] if d['request'] == 'c')
        self.assertIsNone(unassigned_receipt['allocation']['weight'])
        self.assertEqual(unassigned_receipt['allocation']['reason'], 'NO_COMPLIANT_WEIGHT_AVAILABLE')
        ledger = self.desk.inspect()['traffic']['allocation']
        self.assertEqual(ledger['orders_with_dispatch'], 3)
        self.assertEqual(ledger['weights_issued'], 2)
        self.assertEqual(ledger['distinct_weights_issued'], 2)
        self.assertEqual(ledger['unassigned_orders'], 1)

    def test_single_lookup_issues_one_preferred_weight(self):
        self.install_weights([self.weight('w1', 0.01, 0.01), self.weight('w2', 0.05, 0.03)])
        receipt = self.desk.lookup(self.order('solo'), self.reader)
        self.assertEqual(receipt['allocation']['weight'], 'w1')
        self.assertEqual(receipt['allocation']['candidate_rank'], 1)

    def test_rush_flag_must_be_boolean(self):
        self.install_weights([self.weight('w1', 0.01, 0.01)])
        with self.assertRaisesRegex(Problem, 'BOOLEAN_REQUIRED'):
            self.desk.lookup(self.order('bad-rush', rush='yes'), self.reader)

    def test_rush_with_fewer_choices_is_served_before_rush_with_many(self):
        self.install_weights([
            self.weight('inox-a', 0.01, 0.01), self.weight('inox-b', 0.05, 0.03),
            self.weight('brass-only', 0.005, 0.005, material='brass', grade='F2'),
        ])
        result = self.batch(
            self.order('rush-rich', rush=True, materials=['inox', 'brass']),
            self.order('rush-scarce', rush=True, materials=['brass']),
        )
        given = self.assignment_by_request(result)
        self.assertEqual(given['rush-scarce']['weight'], 'brass-only')
        self.assertEqual(given['rush-rich']['weight'], 'inox-a')

    def test_dispatch_runs_under_the_same_published_edition(self):
        self.install_weights([self.weight('w1', 0.01, 0.01), self.weight('w2', 0.05, 0.03)])
        result = self.batch(self.order('a'), self.order('b'))
        self.assertEqual({receipt['edition'] for receipt in result['decisions']}, {1})
        self.assertEqual(result['edition'], 1)
        self.assertEqual(principal('reader').role, 'reader')
