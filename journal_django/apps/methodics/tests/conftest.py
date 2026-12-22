import pytest


@pytest.fixture(scope='session')
def django_db_setup():
    # Full Eduson suite supplies the persistent eduson_test database.
    pass
