import sqlite3
from uuid import uuid4

from robin.app import create_app
from tests.practice_room import PracticeRoom


class CheckpointTests(PracticeRoom):
    def test_checkpoint_recovery_race_retry_expiry_and_job_deletion(self):
        self.assertEqual(self.client.get(self.save).json, {"revision": None})
        create = {"action": "create", "createKey": self.create_key, "revision": None, "state": self.state, "writeId": uuid4().hex}
        revision = self.post(self.save, create).json["revision"]
        self.assertEqual(self.post(self.save, create).json["revision"], revision)
        self.assertEqual(self.post(self.save, {**create, "state": {**self.state, "elapsed": 300}}).status_code, 409)
        change = {**create, "action":"update", "revision": revision, "writeId":uuid4().hex,
                  "state":{**self.state, "phase":"main"}}
        new_rev = self.post(self.save, change).json["revision"]
        self.assertEqual(self.post(self.save, {**change, "writeId":uuid4().hex}).status_code, 409)
        reopened = create_app(self.database, web_enabled=False).test_client()
        self.assertEqual(reopened.get(self.save).json["state"], change["state"])
        self.assertEqual(self.post(self.save, {"action":"delete", "revision":new_rev}).status_code, 200)
        self.assertEqual(self.post(self.save, change).status_code, 409)
        self.assertEqual(self.post(self.save, create).status_code, 409)
        create = {**create, "createKey": self.client.get(self.save).headers["X-Create-Key"], "writeId":uuid4().hex}
        self.assertEqual(self.post(self.save, create).status_code, 200)
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE checkpoints SET expires=0")
        self.assertEqual(create_app(self.database, web_enabled=False).test_client().get(self.save).json, {"revision":None})
        self.assertEqual(self.post(self.save, create).status_code, 409)
        create = {**create, "createKey": self.client.get(self.save).headers["X-Create-Key"], "writeId":uuid4().hex}
        self.assertEqual(self.post(self.save, create).status_code, 200)
        self.client.post(self.job + "/delete", data={"token":self.token})
        self.assertEqual(self.post(self.save, change).status_code, 404)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM checkpoints").fetchone(), (0,))

    def save_state(self, **fields):
        key = self.client.get(self.save).headers.get("X-Create-Key")
        return self.post(self.save, {"action": "create", "createKey": key, "revision": None, "writeId": uuid4().hex, "state": {**self.state, **fields}})

    def test_the_practice_number_and_the_speaking_numbers_are_saved(self):
        for wrong in ({"run": "x"}, {"run": 5}, {"delivery": [{"seconds": "ten"}]}, {"delivery": [{"seconds": -1}]}, {"delivery": [None] * 90}):
            self.assertEqual(self.save_state(**wrong).status_code, 400, wrong)
        good = {"run": "a" * 32, "delivery": [None, {"seconds": 12.5, "words": 30}]}
        self.assertEqual(self.save_state(**good).status_code, 200)
        saved = self.client.get(self.save).json["state"]
        self.assertEqual({key: saved[key] for key in good}, good)

    def test_checkpoint_input_and_duration_switch(self):
        for fields in ({"minutes":15}, {"phase":"unknown"}, {"index":9}, {"elapsed":-1},
                       {"handsFree":"false"}, {"longPauses":1}, {"entries":[{}]}, {"baseline":[None]}, {"phase":"follow"}, {"background":None}):
            response = self.post(self.save, {"action":"create", "createKey":self.client.get(self.save).headers["X-Create-Key"], "revision":None, "writeId":uuid4().hex,
                                             "state":{**self.state, **fields}})
            self.assertEqual(response.status_code, 400, fields)
        for minute in (0, 30, 45, 60):
            payload = {"action":"create", "createKey":self.client.get(self.save).headers["X-Create-Key"], "revision":None, "writeId":uuid4().hex, "state":{**self.state, "minutes":minute}}
            rev = self.post(self.save, payload).json["revision"]
            self.post(self.save, {"action":"delete", "revision":rev})
        self.app.config["TIMED_ENABLED"] = False
        self.assertEqual(self.client.get(self.save).status_code, 404)
        self.assertNotIn(b'id="duration"', self.client.get(self.job+"/room").data)
        self.assertEqual(self.client.get(self.job+"/practice/1").status_code, 200)
