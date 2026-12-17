from django.test.runner import DiscoverRunner


class KeepDbRunner(DiscoverRunner):
    """Keeps the test database between runs.

    Supabase's connection pooler can keep a session open on the test database,
    which makes Django's final "DROP DATABASE" cleanup step fail even though the
    tests passed. Keeping the (empty, throwaway) test database avoids that.
    """

    @classmethod
    def add_arguments(cls, parser):
        super().add_arguments(parser)
        parser.set_defaults(keepdb=True)