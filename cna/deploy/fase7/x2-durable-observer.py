"""Observador temporal X2: solo lecturas JetStream y PostgreSQL de auditoria."""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

import nats
from nats.js.api import AckPolicy
from nats.js.errors import NotFoundError
from audit_svc.config import Settings
from audit_svc.store import Store

STREAM = 'BOOKSTACK_PAGES'
DURABLE = 'audit-svc-pages-v1'


def snapshot(store, page_ids, events):
    with store.connect() as connection:
        created = connection.execute('''SELECT count(DISTINCT entity_id) AS n FROM audit_records
            WHERE type='bookstack.page.created' AND entity_type='page' AND entity_id=ANY(%s)''',
            ([str(page_id) for page_id in page_ids],)).fetchone()['n']
        rows = []
        if events:
            rows = connection.execute('''SELECT event_id, entity_id, type, request_id, actor
                FROM audit_records WHERE event_id=ANY(%s::uuid[])''',
                ([item['event']['event_id'] for item in events],)).fetchall()
    return created, rows


async def observe(mode, plan):
    settings = Settings()
    store = Store(settings)
    ids = set(plan['page_ids'])
    assert len(ids) == 20, 'El plan debe contener 20 paginas distintas.'
    nc = await nats.connect(settings.nats_url, token=settings.nats_token,
                            connect_timeout=5, max_reconnect_attempts=2)
    try:
        js = nc.jetstream()
        deadline = time.monotonic() + (120 if mode == 'baseline' else 90)
        while time.monotonic() < deadline:
            stream = await js.stream_info(STREAM)
            consumer = await js.consumer_info(STREAM, DURABLE)
            assert consumer.config.ack_policy == AckPolicy.EXPLICIT
            assert consumer.config.durable_name == DURABLE
            events = []
            if mode == 'pending':
                start = plan['base_seq'] + 1
                assert stream.state.last_seq-start < 2000, 'Ventana inesperadamente grande.'
                for sequence in range(start, stream.state.last_seq+1):
                    try:
                        message = await js.get_msg(STREAM, seq=sequence)
                    except NotFoundError:
                        continue
                    event = json.loads(message.data)
                    if (event.get('type') == 'bookstack.page.updated'
                            and event.get('payload', {}).get('page_id') in ids):
                        events.append({'seq': sequence, 'event': event})
                assert len(events) <= 20, 'Mas de 20 actualizaciones para las paginas del ensayo.'
            elif mode == 'recovered':
                events = plan['expected_events']
            created, rows = await asyncio.to_thread(snapshot, store, ids, events)
            common = dict(mode=mode, observed_at=datetime.now(timezone.utc).isoformat(),
                          pending=consumer.num_pending, ack_pending=consumer.num_ack_pending,
                          ack_floor=consumer.ack_floor.stream_seq, durable=DURABLE,
                          ack_policy='explicit')
            if mode == 'baseline':
                if created == 20 and consumer.num_pending == 0 and consumer.num_ack_pending == 0:
                    return dict(common, base_seq=stream.state.last_seq, initial_pages_recorded=created)
                print('Preparacion: paginas creadas en auditoria %s/20; pendientes=%s; sin ACK=%s'
                      % (created, consumer.num_pending, consumer.num_ack_pending), flush=True)
            elif mode == 'pending':
                if len(events) == 20:
                    assert {item['event']['payload']['page_id'] for item in events} == ids
                    assert not rows, 'Auditoria ya registro los eventos: S2 no esta detenido durante la comprobacion.'
                    assert consumer.num_pending >= 20, 'No hay 20 mensajes pendientes para el consumidor durable.'
                    return dict(common, expected_events=events, target_events=20, recorded_before_resume=0)
                print('Webhooks de actualizacion almacenados: %s/20.' % len(events), flush=True)
            elif mode == 'recovered':
                expected = {item['event']['event_id']: item['event'] for item in events}
                assert len(expected) == 20
                for row in rows:
                    event = expected[str(row['event_id'])]
                    assert row['type'] == 'bookstack.page.updated'
                    assert row['entity_id'] == str(event['payload']['page_id'])
                    assert row['request_id'] == event['request_id']
                    assert row['actor'] == event['payload']['actor']
                last_seq = max(item['seq'] for item in events)
                if (len(rows) == 20 and consumer.ack_floor.stream_seq >= last_seq
                        and consumer.num_pending == 0 and consumer.num_ack_pending == 0):
                    return dict(common, processed=20, missing=0,
                        records=[dict(event_id=str(row['event_id']), page_id=int(row['entity_id']),
                                      request_id=row['request_id']) for row in rows])
                print('Recuperacion: registrados %s/20; pendientes=%s; sin ACK=%s'
                      % (len(rows), consumer.num_pending, consumer.num_ack_pending), flush=True)
            else:
                raise ValueError('Modo de observacion desconocido.')
            await asyncio.sleep(1)
        raise RuntimeError('No se cumplieron las condiciones del observador X2 en el plazo previsto.')
    finally:
        await nc.close()


if __name__ == '__main__':
    result = asyncio.run(observe(sys.argv[1], json.loads(Path('/plan.json').read_text())))
    print('X2_RESULT='+json.dumps(result, ensure_ascii=False), flush=True)
