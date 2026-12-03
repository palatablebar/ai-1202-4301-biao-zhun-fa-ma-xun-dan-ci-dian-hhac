from .certificate_feed import service as intake
from .mass_editions import service as versions
from .weight_lexicon import service as language
from .bench_lookup import service as finder
from .tolerance_gate import service as review
from .certificate_events import service as signals
from .replacement_slip import service as results
from .weight_dispatch import service as dispatch_service
from .domain import MARKET, FIELD_RULES
from .primitives import Principal, Problem, RequestFrame, integer, key, moment, record, vector
from .store import Store


class Desk:
    def __init__(self, db):
        self.store = Store(db)

    def _write(self,fn,*args):
        with self.store.transaction(write=True) as conn:
            return fn(conn,*args)

    def stage(self, request):
        return self._write(intake.register,request,FIELD_RULES,MARKET)

    def release(self, request):
        def publish(conn):
            upload_id = request.get('batch')
            if upload_id is not None:
                source = key(upload_id,'batch')
                inserts = intake.get(conn,source)['rows']
            elif 'aliases' in request:
                source = 'dictionary'
                inserts = ()
            else:
                raise Problem('RELEASE_HAS_NO_SOURCE')
            return versions.release(conn,request.get('expected'),inserts,request.get('aliases'),source,moment(request.get('at')))
        return self._write(publish)

    def restore(self, request):
        return self._write(versions.restore,request.get('expected'),request.get('target'),moment(request.get('at')))

    def update(self, request):
        def apply(conn):
            deployed = versions.head(conn)
            return signals.write(conn,request,deployed)
        return self._write(apply)

    def lookup(self, request, actor):
        return self.lookup_many({'queries':[request]},actor)['decisions'][0]

    def lookup_many(self, request, actor):
        def responding(conn):
            catalog = versions.head(conn)
            messages = vector(request.get('queries'),'queries',24)
            # Phase 1: validate and adjudicate every order. Guards run here, so a
            # conflicting request id aborts the whole batch before any receipt write.
            stages = [run_query(conn,catalog,record(message,'query'),actor) for message in messages]
            # Phase 2: allocate the shared weight pool, then persist all receipts.
            plan = dispatch_service.dispatch(stages)
            view = dispatch_service.reconcile_plan(plan)
            ledger = {entry['request']: entry for entry in view['assignments']}
            decisions = []
            for stage in stages:
                claim = ledger.get(stage['frame'].request)
                # An explicit dispatch record, even when no weight could be issued,
                # so the status ledger can distinguish an unassigned order from a
                # receipt produced before dispatch accounting existed.
                receipt = {**stage['response'],
                           'allocation': claim if claim is not None else dispatch_service.empty_claim(stage['frame'])}
                results.persist(conn,stage['original'],stage['identity'],stage['signature'],
                                stage['frame'],stage['terms'],stage['policy'],receipt)
                decisions.append(receipt)
            return {'edition':catalog.number,'decisions':decisions,'allocation':view}
        return self._write(responding)

    def bootstrap(self, plan):
        with self.store.transaction(write=True) as con:
            latest = versions.head(con)
            if latest.number:
                raise Problem('BOOTSTRAP_REQUIRES_EMPTY_DESK',status=409)
            accepted = intake.register(con,plan['feed'],FIELD_RULES,MARKET)
            edition = versions.release(con,0,intake.get(con,accepted['batch'])['rows'],plan['aliases'],accepted['batch'],plan['at'])
            current = versions.head(con)
            applied = [signals.write(con,event,current) for event in plan['before']]
            return {'import':accepted,'release':edition,'signals':applied}

    def inspect(self):
        with self.store.transaction() as conn:
            live = versions.head(conn)
            return {'edition':live.number,'stamp':live.stamp,'current_records':len(live.rows),
                    'remembered_withdrawals':len(live.tombstones),'dictionary_entries':len(live.aliases),
                    'history':versions.history(conn,40),'traffic':results.reconcile(conn)}

    def health(self):
        return self.store.healthy()


def run_query(conn, catalog, request, actor):
    event = RequestFrame.read(request,actor)
    if event.follows is not None and actor.name=='anonymous':
        raise Problem('CONVERSATION_REQUIRES_IDENTITY',status=401)
    identity = f'{actor.market}:{actor.role}:{actor.name}'
    prior, signature = results.guard(conn,identity,event.request,request)
    back_reference = results.previous(conn,identity,event.follows)
    interpreted = language.prepare(event,catalog,back_reference)
    now = signals.snapshot(conn,catalog,event.at)
    found = finder.retrieve(interpreted,catalog,event,now)
    decision = review.decide(found,now,event,interpreted)
    response = results.issue(conn,prior,identity,signature,event,interpreted,found,decision)
    return {'frame':event,'terms':interpreted,'retrieval':found,'decision':decision,'policy':decision,
            'response':response,'original':prior,'identity':identity,'signature':signature}


def query(conn, catalog, request, actor):
    stage = run_query(conn,catalog,request,actor)
    return results.persist(conn,stage['original'],stage['identity'],stage['signature'],
                           stage['frame'],stage['terms'],stage['policy'],stage['response'])


def principal(role, identity=None):
    return Principal(identity or 'local-console',role,MARKET)
