from contextlib import closing
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import agent_relay
import bridge
from hub import Problem, Room
import workspace


# Keep synthetic credentials out of a contributor's Keychain / Secret Service.
@patch("credential_vault.save", new=lambda token: None)
class ManagedRelayTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.hub = Room(self.root, self.root / 'room.sqlite3')
        try:
            from managed_relay import ManagedRelay
        except ModuleNotFoundError as error:
            if error.name != 'managed_relay':
                raise
            self.fail('ManagedRelay backend is missing')
        self.relay = ManagedRelay(self.hub)
        self.addCleanup(self.relay.stop)
        timer = patch('managed_relay.POLL_SECONDS', 0.02)
        timer.start()
        self.addCleanup(timer.stop)

    def send(self, room, body):
        return self.hub.send({'room': room, 'token': str(uuid4()), 'body': body})

    def wait_for(self, action):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = action()
            if result:
                return result
            time.sleep(0.02)
        self.fail('Managed worker did not reach the expected state')

    def pickle_pair(self, bot='피클'):
        pair = self.hub.connections.connect({'room': 1, 'label': 'Existing Pickle',
            'spec': {'kind': 'paired', 'service': '피클'}}, 9999)
        token = next(iter(pair['config']['mcpServers'].values()))['env']['BOTZIP_BRIDGE_TOKEN']
        with closing(self.hub.connect()) as db, db:
            bridge.handle(db, token, 'hello', {})
            self.hub.connections.invite(db, {'room': 1, 'connection': pair['id'],
                'name': bot, 'role': 'Existing role'}, set(), True)
            db.execute("INSERT INTO rooms(project_id,name,focus) VALUES(1,'Other room','')")
            dm = workspace.open_direct(db, {'project': 1, 'name': bot}, {bot})['id']
            fingerprint = tuple(db.execute('SELECT * FROM bridge_agents').fetchone())
        return pair['id'], dm, fingerprint

    def test_pickle_adopts_existing_dm_and_resumes_inflight_sheet_reply(self):
        owner, dm, fingerprint = self.pickle_pair()
        self.assertEqual(dm, 3)
        group = self.send(1, '@피클 그룹 비공개')
        key_path = self.root / 'private-account.json'
        key_path.write_text('{"type":"service_account"}', encoding='utf-8')
        key_path.chmod(0o600)
        payload = {'room': dm, 'service': '피클', 'mode': 'sheets', 'bot': '피클', 'consent': True,
                   'sheet': 'dedicated-sheet-id', 'google_key': str(key_path)}
        rows = [agent_relay.HEADER]
        writes = []

        def sheets(url, headers, data=None, **_options):
            self.assertIn('https://sheets.googleapis.com/', url)
            self.assertEqual(headers, {'Authorization': 'Bearer example'})
            if data:
                self.assertIn('valueInputOption=RAW', url)
                row = data['values'][0]
                writes.append(row[1])
                rows.append(row)
            return {'values': rows}

        with (patch('agent_relay.google_credentials', return_value=lambda: {'Authorization': 'Bearer example'}),
              patch('agent_relay.exchange', side_effect=sheets)):
            result = self.relay.configure(payload, 9999)
            self.assertEqual((result['connection_id'], result['room'], result['service']), (owner, dm, '피클'))
            self.assertNotIn(str(key_path), json.dumps(self.relay.status()))
            turn = self.send(dm, '=DM 요청')
            self.wait_for(lambda: len(rows) > 1)
            self.relay.stop()
            rows[1][2], rows[1][4] = 'done', '시트 응답'
            from managed_relay import ManagedRelay
            restarted = ManagedRelay(Room(self.root, self.hub.database))
            try:
                restarted.restore()
                self.wait_for(lambda: self.hub.history(dm)[0]['status'] == 'done')
            finally:
                restarted.stop()
        self.assertEqual(writes, ['=DM 요청'])
        self.assertEqual((self.hub.history(dm)[0]['id'], self.hub.history(dm)[0]['reply']), (turn, '시트 응답'))
        self.assertEqual((self.hub.history(1)[0]['id'], self.hub.history(1)[0]['status']), (group, 'waiting_agent'))
        with closing(self.hub.connect()) as db:
            self.assertEqual(tuple(db.execute('SELECT * FROM bridge_agents').fetchone()), fingerprint)
            self.assertEqual(tuple(db.execute('SELECT connection_id FROM bridge_replies WHERE turn=?',
                                              (turn,)).fetchone()), (owner,))
            self.assertEqual(db.execute("SELECT role FROM connection_bots WHERE name='피클'").fetchone()[0], 'Existing role')

    def test_cue_uses_supplied_task_and_keeps_key_out_of_response_and_sqlite(self):
        key = 'cue-synthetic-secret'
        calls = {}

        def manus(url, headers, data=None, **_options):
            self.assertEqual(headers, {'x-manus-api-key': key})
            if data:
                self.assertTrue(url.endswith('/task.sendMessage'))
                self.assertEqual(data['task_id'], 'task-123')
                calls['reference'] = data['structured_output_schema']['properties']['reference']['enum'][0]
                return {'ok': True}
            self.assertIn('task_id=task-123', url)
            return {'ok': True, 'messages': [{'type': 'structured_output_result', 'structured_output_result': {
                'success': True, 'value': {'reference': calls['reference'], 'reply': 'Cue reply'}}}]}

        with patch('agent_relay.exchange', side_effect=manus):
            result = self.relay.configure({'room': 1, 'service': 'Cue', 'mode': 'cue', 'bot': 'Cue',
                'consent': True, 'task': 'task-123', 'secret': key}, 9999)
            dm = result['room']
            self.relay.stop()
            from managed_relay import ManagedRelay
            restarted = ManagedRelay(Room(self.root, self.hub.database))
            self.addCleanup(restarted.stop)
            restarted.restore()
            if not result['persistent']:
                self.assertEqual(restarted.status()['relays'][0]['status'], 'key_required')
                restarted.configure({'room': dm, 'service': 'Cue', 'mode': 'cue', 'consent': True,
                                     'task': 'task-123', 'secret': key}, 9999)
            self.send(dm, 'Cue question')
            self.wait_for(lambda: self.hub.history(dm)[0]['reply'] == 'Cue reply')
            self.assertEqual(self.hub.history(1), [])
            restarted.stop()
        self.assertNotIn(key, json.dumps(result) + json.dumps(self.relay.status()))
        self.assertNotIn(key.encode(), Path(self.hub.database).read_bytes())

    def test_main_collects_dots_and_two_private_workers_in_original_group(self):
        key = self.root / 'account.json'
        key.write_text('{}')
        key.chmod(0o600)
        sheets = {'pickle-private-sheet': [agent_relay.HEADER], 'muse-private-sheet': [agent_relay.HEADER]}
        pickle, muse = sheets.values()

        def exchange(url, headers, data=None):
            rows = sheets[url.split('/spreadsheets/')[1].split('/')[0]]
            if data:
                rows.extend(data['values'])
            return {'values': rows}

        def dots(spec, payload, token):
            prompt = payload['messages'][1]['content']
            marker = re.search('BOTZIP-[a-f0-9]+', prompt)
            answer = marker[0] if marker else 'Dot 회신'
            return {'choices': [{'message': {'content': answer}}]}

        plan = json.dumps({'tasks': [{'agent': name, 'instruction': name + ' 조사'}
                                     for name in ['피클', 'Muse', 'dots']]})
        self.addCleanup(self.hub.relay.stop)
        with (patch('agent_relay.google_credentials', return_value=lambda: {}),
              patch('agent_relay.exchange', side_effect=exchange), patch('team._http', side_effect=dots),
              patch('hub.ask_codex', side_effect=[plan, '종합 완료']) as main,
              patch('hub.RELAY_TIMEOUT', 5)):
            dms = []
            for service, sheet in zip(['피클', 'Muse'], sheets):
                result = self.hub.relay.configure({'room': 1, 'service': service, 'mode': 'sheets',
                    'consent': True, 'delegate': True, 'sheet': sheet, 'google_key': str(key)}, 9999)
                dms.append(result['room'])
            registry = self.hub.connections
            dot = registry.connect({'room': 1, 'label': 'dots', 'spec': {'kind': 'openai',
                'url': 'http://127.0.0.1:8766/v1/chat/completions', 'model': 'dots', 'timeout_seconds': 660}}, 9999)
            with closing(self.hub.connect()) as db, db:
                registry.invite(db, {'room': 1, 'connection': dot['id'], 'name': 'dots', 'role': '분석'}, set(), True)
                self.assertEqual(self.hub.relay.routes(db), {'피클': {1: dms[0]}, 'Muse': {1: dms[1]}})
            request = {'room': 1, 'token': str(uuid4()), 'body': '@메인 세 명에게 맡겨줘'}
            lead = self.hub.send(request, background=True)
            self.assertEqual(self.hub.send(request), lead)
            self.wait_for(lambda: len(pickle) == len(muse) == 2)
            self.assertEqual([pickle[1][1], muse[1][1]], ['피클 조사', 'Muse 조사'])
            with closing(self.hub.connect()) as db:
                for result in self.hub.relay.status()['relays']:
                    self.assertFalse(bridge._inbox(db, result['connection_id'], {}, exclude_managed=True)['items'])
            muse[1][2], muse[1][4] = 'failed', '권한 필요'
            self.wait_for(lambda: any(t['reply'] == '권한 필요' for t in self.hub.history()))
            self.assertEqual(main.call_count, 1)
            pickle[1][2], pickle[1][4] = 'done', '피클 회신'
            self.wait_for(lambda: self.hub.history()[0]['status'] == 'done')
            summary, *children = self.hub.history()
            self.assertEqual({t['bot']: t['reply'] for t in children if t['parent'] == lead},
                             {'피클': '피클 회신', 'Muse': '권한 필요', 'dots': 'Dot 회신'})
            self.assertEqual([self.hub.history(dm) for dm in dms], [[], []])
            self.assertIn('종합 완료', summary['reply'])
            for child in children:
                self.assertIn(child['reply'], main.call_args.args[-1])
            self.hub.relay.stop()

    def test_main_requires_active_consent_and_expires_without_resubmitting(self):
        self.pickle_pair()
        with closing(self.hub.connect()) as db, db:
            db.execute("UPDATE rooms SET members=? WHERE id=1", (json.dumps(['피클']),))
        key = self.root / 'key.json'
        key.write_text('{}')
        key.chmod(0o600)
        data = {'room': 1, 'service': '피클', 'mode': 'sheets', 'consent': True,
                'sheet': 'dedicated-sheet-id', 'google_key': str(key)}
        with (patch('agent_relay.google_credentials', return_value=lambda: {}),
              patch('agent_relay.exchange', return_value={'values': [agent_relay.HEADER]}),
              patch('hub.ask_codex', return_value='{"tasks":[{"agent":"피클","instruction":"확인"}]}'),
              patch('hub.RELAY_TIMEOUT', 0.2)):
            self.hub.relay.configure(data, 9999)
            try:
                with self.assertRaises(Problem):
                    self.send(1, '@메인 확인')
                self.hub.relay.configure({**data, 'delegate': True}, 9999)
                self.send(1, '@메인 확인')
                lead, job = self.hub.history()
                self.assertEqual((lead['status'], job['status']), ('error', 'error'))
                self.assertIn('초과', lead['tasks'][0]['result'])
            finally:
                self.hub.relay.stop()
            with self.assertRaises(Problem):
                self.send(1, '@메인 확인')

    def test_gateway_requires_consent_and_rejects_unapproved_target_change(self):
        data = {'room': 1, 'service': 'vooy', 'mode': 'gateway', 'bot': 'vooy',
                'url': 'https://example.invalid/adapter', 'secret': 'adapter-test-secret'}
        requests = []

        def adapter(url, headers, payload=None, **_options):
            self.assertEqual(headers, {'Authorization': 'Bearer adapter-test-secret'})
            self.assertTrue(url.startswith(data['url'] + '/jobs'))
            if payload:
                requests.append(payload)
                return None
            return {'request_id': requests[0]['request_id'], 'status': 'done', 'reply': 'Adapter reply'}

        with patch('agent_relay.exchange', side_effect=adapter):
            with self.assertRaises(ValueError):
                self.relay.configure(data, 9999)
            with self.assertRaises(ValueError):
                self.relay.configure({**data, 'consent': True, 'url': 'http://example.invalid/adapter'}, 9999)
            self.assertEqual(self.relay.status(), {'relays': []})
            result = self.relay.configure({**data, 'consent': True}, 9999)
            with self.assertRaises(ValueError):
                self.relay.configure({**data, 'consent': True, 'url': 'https://other.invalid'}, 9999)
            self.send(result['room'], 'Adapter question')
            self.wait_for(lambda: self.hub.history(result['room'])[0]['reply'] == 'Adapter reply')
        self.assertEqual([item['text'] for item in requests], ['Adapter question'])

    def test_group_setup_reuses_pickle_alias_instead_of_creating_another_bot(self):
        owner, dm, _ = self.pickle_pair('Pickle')
        key_path = self.root / 'private-account.json'
        key_path.write_text('{}', encoding='utf-8')
        key_path.chmod(0o600)
        with (patch('agent_relay.google_credentials', return_value=lambda: {}),
              patch('agent_relay.exchange', return_value={'values': [agent_relay.HEADER]})):
            result = self.relay.configure({'room': 1, 'service': '피클', 'mode': 'sheets', 'consent': True,
                                          'sheet': 'dedicated-sheet-id', 'google_key': str(key_path)}, 9999)
        self.assertEqual((result['bot'], result['room'], result['connection_id']), ('Pickle', dm, owner))

    def test_revoked_pair_cannot_be_restored(self):
        data = {'room': 1, 'service': 'Instinct', 'mode': 'gateway', 'consent': True,
                'url': 'https://example.invalid/adapter', 'secret': 'adapter-test-secret'}
        result = self.relay.configure(data, 9999)
        self.hub.connections.close_connection({'room': 1, 'id': result['connection_id']})
        self.wait_for(lambda: self.relay.status()['relays'][0]['status'] == 'error')
        self.relay.stop()
        self.relay.restore()
        self.assertEqual(self.relay.status()['relays'][0]['status'], 'error')
        with self.assertRaises(ValueError):
            self.relay.configure(data, 9999)

    def test_first_adoption_preserves_preexisting_pending_dm(self):
        owner, dm, fingerprint = self.pickle_pair()
        turn = self.send(dm, 'Preexisting question')
        key = self.root / 'key.json'
        key.write_text('{}', encoding='utf-8')
        key.chmod(0o600)
        with (patch('agent_relay.google_credentials', return_value=lambda: {}),
              patch('agent_relay.exchange', return_value={'values': [agent_relay.HEADER]}) as exchange):
            with self.assertRaises(ValueError):
                self.relay.configure({'room': dm, 'service': '피클', 'mode': 'sheets', 'consent': True,
                                      'sheet': 'dedicated-sheet-id', 'google_key': str(key)}, 9999)
            self.assertTrue(all(len(call.args) < 3 for call in exchange.call_args_list))
        self.assertEqual(self.relay.status(), {'relays': []})
        self.assertEqual((self.hub.history(dm)[0]['id'], self.hub.history(dm)[0]['status']), (turn, 'waiting_agent'))
        with closing(self.hub.connect()) as db:
            self.assertEqual(tuple(db.execute('SELECT * FROM bridge_agents WHERE name=?',
                                              (owner,)).fetchone()), fingerprint)

    def test_sheets_workboxes_require_valid_headers_before_pairing(self):
        key = self.root / 'key.json'
        key.write_text('{}', encoding='utf-8')
        key.chmod(0o600)
        with (patch('agent_relay.google_credentials', return_value=lambda: {}),
              patch('agent_relay.exchange', return_value={'values': []}) as exchange):
            for service in ('vooy', '키링'):
                data = {'room': 1, 'service': service, 'mode': 'sheets', 'consent': True,
                        'sheet': 'dedicated-sheet-' + ('vooy' if service == 'vooy' else 'keyring'),
                        'google_key': str(key)}
                exchange.return_value = {'values': []}
                with self.assertRaisesRegex(ValueError, 'Tasks'):
                    self.relay.configure(data, 9999)
                with closing(self.hub.connect()) as db:
                    self.assertIsNone(db.execute('SELECT 1 FROM connections WHERE label=?', (service,)).fetchone())
                exchange.return_value = {'values': [agent_relay.HEADER]}
                result = self.relay.configure(data, 9999)
                self.assertEqual((result['service'], result['mode']), (service, 'sheets'))


if __name__ == '__main__':
    unittest.main()
