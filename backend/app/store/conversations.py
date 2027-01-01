"""Private conversation drafts, separate from saved plan preferences."""
from copy import deepcopy
from app.store.profiles import profile_key, _profile_lock
from app.store.memory import _write_private_json
import json

class ConversationConflict(Exception):
    pass

class ConversationStore:
    def __init__(self, profiles):
        self.profiles = profiles
    def _ref(self, owner):
        return self.profiles.db.collection('coach_conversations').document(profile_key(owner))
    def _path(self, owner):
        return self.profiles._path(owner).with_suffix('.coach.json')
    def read(self, owner):
        if self.profiles.db is not None:
            doc=self._ref(owner).get()
            return doc.to_dict() if doc.exists else {'version':0,'turns':[]}
        path=self._path(owner)
        return json.loads(path.read_text()) if path.exists() else {'version':0,'turns':[]}
    def save(self, owner, version, record):
        value={**deepcopy(record),'version':version+1}
        if self.profiles.db is not None:
            from google.cloud.firestore_v1 import LastUpdateOption
            from google.api_core.exceptions import AlreadyExists, FailedPrecondition, NotFound
            ref=self._ref(owner); doc=ref.get()
            if (doc.to_dict().get('version',0) if doc.exists else 0)!=version:raise ConversationConflict()
            try:
                if doc.exists:ref.update(value,option=LastUpdateOption(doc.update_time))
                else:ref.create(value)
            except (AlreadyExists,FailedPrecondition,NotFound):raise ConversationConflict() from None
        else:
            path=self._path(owner)
            with _profile_lock(path.with_suffix('.lock')):
                if self.read(owner)['version']!=version:raise ConversationConflict()
                _write_private_json(path,value)
        return value
