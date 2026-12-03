from .allocate import allocate
from .contracts import DispatchPlan, OrderClaim


def build_claims(stages):
    """Each stage is a dict carrying the request frame and its tolerance-gate
    ServiceResult. Only adjudicated eligible candidates are offered; withheld
    candidates (expired certificates, material mismatch, tolerance breach) are
    never part of a claim."""
    claims = []
    for position, stage in enumerate(stages):
        claim = OrderClaim(stage['frame'].request, stage['frame'].rush,
                           position, tuple(stage['decision'].allowed))
        claims.append(claim)
    return claims


def dispatch(stages):
    plan = allocate(build_claims(stages))
    return plan


def reconcile_plan(plan):
    """Ledger view used by receipts and the operating status summary."""
    return {
        'summary': plan.summary,
        'assignments': [item.as_receipt() for item in plan.assignments],
        'unassigned_requests': list(plan.unassigned),
        'contested_weights': plan.conflicts,
    }


def empty_claim(frame):
    """Explicit record for an order that no compliant weight could be signed to."""
    return {'request': frame.request, 'rush': frame.rush, 'weight': None,
            'candidate_rank': None, 'tolerance_margin_mg': None, 'reason': 'NO_COMPLIANT_WEIGHT_AVAILABLE'}
