"""The full composer-to-assembly path with four research handoffs."""

from podgen.writing.hosts import ShowHosts
from tests.episode_production_support import setup_episode
from tests.support.dialogue_recording import HOSTS
from tests.support.hour_recording import Recording, record_hour


def test_web_hour_reaches_both_hosts_with_selected_followups_only(
    web, repo, scope, producer, monkeypatch, show_body
):
    episode = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=Recording(4)
    )
    assert episode[3].selected == ["X3", "X4"]
    record_hour(web, show_body, episode)
