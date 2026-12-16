from uuid import uuid4

from podgen.persistence.repository import Repository
from podgen.web.identity import access, sessions
from podgen.web.store import WebStore


def sign_in(database, *, subject=None, provision=None, previous=None):
    identity = sessions.Identity("https://issuer.example", subject or str(uuid4()))
    return sessions.sign_in(database, identity, provision or (lambda *_: None), previous=previous)


def workspace(database, objects, secret, project=None, *, funding=None):
    if not project:
        project = sessions.describe(database, secret)["workspaces"][0]["project_id"]
    with database.read_transaction() as tx:
        grant, _ = access.resolve(tx, sessions.fingerprint(secret), project)
    repo = Repository(database, objects, grant.actor_id, purpose="evaluation")
    return WebStore(repo, project, grant=grant, funding=funding)
