from decimal import Decimal, InvalidOperation

from .contracts import Assignment, DispatchPlan, OrderClaim


def _margin(decision):
    raw = decision.details.get('tolerance_margin_mg')
    try:
        return Decimal(str(raw))
    except (InvalidOperation, TypeError):
        return Decimal(0)


def service_order(claims):
    """Urgent orders go first; among equal urgency the order with the fewest
    compliant choices is served first so scarce pools still get matched; the
    original batch position breaks every remaining tie."""
    return sorted(enumerate(claims), key=lambda pair: (not pair[1].rush,
                                                       pair[1].scarcity,
                                                       pair[0]))


def allocate(claims):
    """Issue at most one weight per order. A weight can be signed to a single
    order, so once a key is taken later orders must fall back to their next
    compliant candidate. Candidates arrive already adjudicated and ordered by
    the tolerance gate (largest tolerance margin first)."""
    taken = {}
    assignments = {}
    conflicts = []
    for _, claim in service_order(claims):
        issued = None
        for rank, decision in enumerate(claim.candidates, 1):
            key = decision.hit.row['key']
            if key in taken:
                conflicts.append({'request': claim.request, 'weight': key,
                                  'held_by': taken[key], 'candidate_rank': rank})
                continue
            issued = Assignment(claim.request, claim.rush, key, rank,
                                str(decision.details.get('tolerance_margin_mg')),
                                decision.reason)
            taken[key] = claim.request
            break
        if issued is not None:
            assignments[claim.request] = issued

    ordered = tuple(assignments[claim.request] for claim in claims if claim.request in assignments)
    unassigned = tuple(claim.request for claim in claims if claim.request not in assignments)
    summary = {
        'orders': len(claims),
        'assigned': len(ordered),
        'unassigned': len(unassigned),
        'rush_orders': sum(claim.rush for claim in claims),
        'rush_assigned': sum(1 for item in ordered if item.rush),
        'weights_issued': len(taken),
        'conflicts': len(conflicts),
    }
    return DispatchPlan(ordered, unassigned, tuple(conflicts), summary)
