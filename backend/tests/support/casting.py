"""Offline voices shared by the web API tests."""


class Voices:
    def validate(self, preset, cast):
        pass

    def get(self, preset, identity):
        return dict(id=identity, display_name=identity)
