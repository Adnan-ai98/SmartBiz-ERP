from apps.core.tasks import ping


def test_celery_sample_task_runs_eagerly():
    assert ping.delay("hello").get(timeout=5) == "hello"
