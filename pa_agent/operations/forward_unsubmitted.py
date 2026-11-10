"""Read explicit dispatch markers and bound Worker receipts; never infer submission."""
from pa_agent.execution.demo_contracts import DemoIntent,DemoReceipt,digest
from pa_agent.execution.demo_spool import read_json


def unsubmitted_intents(db,paths,*,now_ms,limit):
    files=sorted((paths.intents/'dispatch').glob('*.json'))
    values=[]
    incomplete=len(files)>limit
    for path in files[:limit]:
        try:
            intent=DemoIntent.model_validate(read_json(path))
            if path.name!=digest([intent.cutover_id,intent.task_id])+'.json':
                raise ValueError('dispatch_binding')
            if db.execute('SELECT 1 FROM intents WHERE id=?',(intent.content_digest,)).fetchone():
                continue
            receipt_path=paths.receipts/f'intent-{intent.content_digest}.json'
            state,reason='dispatch_unknown','worker_receipt_missing'
            zero_known_at = None
            if receipt_path.is_file():
                receipt=DemoReceipt.model_validate(read_json(receipt_path))
                if ((receipt.intent_digest,receipt.task_id,receipt.cutover_id)
                        !=(intent.content_digest,intent.task_id,intent.cutover_id)):
                    raise ValueError('receipt_binding')
                if not intent.generated_at_ms<=receipt.accepted_at_ms<=now_ms:
                    raise ValueError('receipt_chronology')
                if receipt.disposition=='rejected' and receipt.reason in {
                        'skipped_cutover','decision_expired','instrument_disabled'}:
                    state,reason='rejected',receipt.reason
                    zero_known_at=receipt.accepted_at_ms
                else:
                    reason='receipt_without_execution_ledger'
            values.append((intent,dict(trade_state=state,reason=reason,filled='0',request=None,
                                       zero_entry_known_at_ms=zero_known_at)))
        except (OSError,ValueError,TypeError,KeyError):
            incomplete=True
    return values,incomplete
