from dataclasses import dataclass, field


@dataclass(frozen=True)
class OrderClaim:
    """One order's pool of compliant candidates, before any weight is issued."""
    request: str
    rush: bool
    sequence: int
    # Each entry is a tolerance-gate Decision that was ruled eligible.
    candidates: tuple = ()

    @property
    def scarcity(self):
        return len(self.candidates)


@dataclass(frozen=True)
class Assignment:
    request: str
    rush: bool
    key: str
    rank: int
    tolerance_margin_mg: str
    reason: str

    def as_receipt(self):
        return {'request': self.request, 'rush': self.rush, 'weight': self.key,
                'candidate_rank': self.rank, 'tolerance_margin_mg': self.tolerance_margin_mg,
                'reason': self.reason}


@dataclass(frozen=True)
class DispatchPlan:
    assignments: tuple[Assignment, ...] = ()
    unassigned: tuple[str, ...] = ()
    conflicts: tuple[dict, ...] = ()
    summary: dict = field(default_factory=dict)
