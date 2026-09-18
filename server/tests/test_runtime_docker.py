import time

import cloudpickle
import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression

from serving.runtime import ContainerRuntimeError, DockerRuntime, wait_healthy


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class FakeHttpClient:
    """Returns each queued status in turn, then repeats the last one forever.

    `None` means "connection refused", which is what a container that is still booting
    actually does.
    """

    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if status is None:
            raise ConnectionError("refused")
        return FakeResponse(status)


def test_wait_healthy_returns_true_as_soon_as_health_answers_ok():
    client = FakeHttpClient([200])

    assert wait_healthy(url="http://localhost:1/health", timeout=5.0, client=client) is True


def test_wait_healthy_keeps_polling_while_the_container_is_still_starting():
    # A container that refuses connections for a moment is normal, not a failure.
    client = FakeHttpClient([None, None, 200])

    assert wait_healthy(
        url="http://localhost:1/health", timeout=5.0, client=client, interval=0.01
    ) is True
    assert client.calls == 3


def test_wait_healthy_gives_up_at_the_timeout():
    client = FakeHttpClient([None])

    assert wait_healthy(
        url="http://localhost:1/health", timeout=0.2, client=client, interval=0.01
    ) is False


def test_docker_runtime_reads_the_assigned_host_port_back_after_starting():
    class FakeContainer:
        id = "container-abc"
        ports = {"8000/tcp": [{"HostIp": "0.0.0.0", "HostPort": "49312"}]}

        def reload(self):
            pass

    class FakeContainers:
        def __init__(self):
            self.run_kwargs = None

        def run(self, tag, **kwargs):
            self.run_kwargs = {"tag": tag, **kwargs}
            return FakeContainer()

    class FakeDocker:
        def __init__(self):
            self.containers = FakeContainers()

    fake = FakeDocker()
    runtime = DockerRuntime(client=fake)

    result = runtime.run(tag="verity-model:mv_1")

    assert result == {
        "container_id": "container-abc",
        "host_port": 49312,
        "endpoint_url": "http://localhost:49312",
    }
    # Ephemeral port: Docker assigns, we read back. No port registry to drift.
    assert fake.containers.run_kwargs["ports"] == {"8000/tcp": None}
    assert fake.containers.run_kwargs["detach"] is True


def test_docker_runtime_wraps_a_build_failure_in_a_container_runtime_error():
    class FakeImages:
        def build(self, **kwargs):
            raise ValueError("dependency resolution failed")

    class FakeDocker:
        images = FakeImages()

    runtime = DockerRuntime(client=FakeDocker())

    with pytest.raises(ContainerRuntimeError) as excinfo:
        runtime.build(context_dir="/tmp/ctx", tag="verity-model:mv_1")

    # The reason has to survive: it is what lands in deployment.error.
    assert "dependency resolution failed" in str(excinfo.value)


def test_docker_runtime_wraps_a_stop_failure_rather_than_leaking_the_sdk_exception():
    class FakeContainers:
        def get(self, container_id):
            raise KeyError("no such container")

    class FakeDocker:
        containers = FakeContainers()

    runtime = DockerRuntime(client=FakeDocker())

    with pytest.raises(ContainerRuntimeError):
        runtime.stop(container_id="gone")


@pytest.mark.docker
def test_a_real_image_builds_starts_and_answers_health(tmp_path):
    """The only test that needs a Docker daemon. Skipped when one isn't reachable."""
    from serving.build import image_tag, render_context

    model = LogisticRegression().fit(
        np.array([[0.0, 1.0], [1.0, 0.0], [0.5, 0.5], [0.2, 0.8]]),
        np.array([0, 1, 0, 1]),
    )
    render_context(
        dest=tmp_path,
        payload=cloudpickle.dumps(model),
        io_schema={
            "n_features": 2,
            "feature_names": None,
            "classes": [0, 1],
            "has_predict_proba": True,
        },
        environment={
            "python_version": "3.12",
            "packages": {
                "scikit-learn": _installed("scikit-learn"),
                "numpy": _installed("numpy"),
                "cloudpickle": _installed("cloudpickle"),
            },
        },
    )

    runtime = DockerRuntime()
    tag = image_tag("mv_itest")
    runtime.build(context_dir=str(tmp_path), tag=tag)
    started = runtime.run(tag=tag)
    try:
        assert wait_healthy(url=f"{started['endpoint_url']}/health", timeout=90.0)
    finally:
        runtime.stop(container_id=started["container_id"])


def _installed(distribution):
    from importlib.metadata import version

    return version(distribution)


from serving.runtime import FargateRuntime, runtime_for

ECR_REPO = "504509954111.dkr.ecr.us-east-1.amazonaws.com/verity/verity-model"


class FakeDockerRuntimeForFargate:
    """Stands in for the DockerRuntime FargateRuntime delegates local builds to."""

    def __init__(self):
        self.built = []
        self.client = FakeDockerClientForPush()

    def build(self, *, context_dir, tag):
        self.built.append({"context_dir": context_dir, "tag": tag})


class FakeDockerClientForPush:
    def __init__(self, push_log=None):
        self.tag_calls = []
        self.push_calls = []
        self.images = self
        self._push_log = push_log if push_log is not None else [{"status": "Pushed"}]

    def get(self, tag):
        return FakeImageForPush(self)

    def push(self, repository, tag=None, stream=False, decode=False, auth_config=None):
        self.push_calls.append(
            {"repository": repository, "tag": tag, "stream": stream, "decode": decode,
             "auth_config": auth_config}
        )
        return iter(self._push_log)


class FakeImageForPush:
    def __init__(self, client):
        self._client = client

    def tag(self, repository, tag):
        self._client.tag_calls.append({"repository": repository, "tag": tag})


class FakeEcrClient:
    def __init__(self):
        import base64

        token = base64.b64encode(b"AWS:fake-password").decode()
        self._token = token

    def get_authorization_token(self):
        return {
            "authorizationData": [
                {
                    "authorizationToken": self._token,
                    "proxyEndpoint": "https://504509954111.dkr.ecr.us-east-1.amazonaws.com",
                }
            ]
        }


def _fargate_runtime(docker_runtime=None, ecr_client=None):
    return FargateRuntime(
        region="us-east-1",
        cluster="verity-cluster",
        ecr_repository_uri=ECR_REPO,
        execution_role_arn="arn:aws:iam::504509954111:role/verity-ecs-task-execution-role",
        subnets=["subnet-a", "subnet-b"],
        security_group="sg-abc",
        log_group="/ecs/verity-model",
        docker_runtime=docker_runtime or FakeDockerRuntimeForFargate(),
        ecs_client=object(),  # unused by build()
        ecr_client=ecr_client or FakeEcrClient(),
        ec2_client=object(),  # unused by build()
    )


def test_fargate_build_delegates_the_local_build_to_docker_runtime():
    docker_runtime = FakeDockerRuntimeForFargate()
    runtime = _fargate_runtime(docker_runtime=docker_runtime)

    runtime.build(context_dir="/tmp/ctx", tag="verity-model:mv_1")

    assert docker_runtime.built == [{"context_dir": "/tmp/ctx", "tag": "verity-model:mv_1"}]


def test_fargate_build_pushes_with_the_freshly_fetched_ecr_token():
    # Passed on the push itself, not via client.login(): docker-py's login() returns
    # early without re-authenticating when ~/.docker/config.json already holds an entry
    # for this registry and username, and ECR tokens expire after 12 hours — so a login
    # from a previous day silently won, and the push 403'd.
    docker_runtime = FakeDockerRuntimeForFargate()
    runtime = _fargate_runtime(docker_runtime=docker_runtime)

    runtime.build(context_dir="/tmp/ctx", tag="verity-model:mv_1")

    auth = docker_runtime.client.push_calls[0]["auth_config"]
    assert auth["username"] == "AWS"
    assert auth["password"] == "fake-password"
    assert auth["serveraddress"] == "https://504509954111.dkr.ecr.us-east-1.amazonaws.com"


def test_fargate_build_tags_and_pushes_the_image_under_the_ecr_uri():
    docker_runtime = FakeDockerRuntimeForFargate()
    runtime = _fargate_runtime(docker_runtime=docker_runtime)

    runtime.build(context_dir="/tmp/ctx", tag="verity-model:mv_1")

    assert docker_runtime.client.tag_calls == [{"repository": ECR_REPO, "tag": "mv_1"}]
    push = docker_runtime.client.push_calls[0]
    assert (push["repository"], push["tag"], push["stream"], push["decode"]) == (
        ECR_REPO, "mv_1", True, True
    )


def test_fargate_build_raises_when_the_ecr_push_log_reports_an_error():
    docker_runtime = FakeDockerRuntimeForFargate()
    docker_runtime.client = FakeDockerClientForPush(
        push_log=[
            {"status": "Pushing"},
            {"errorDetail": {"message": "denied: requested access to the resource is denied"}, "error": "denied: requested access to the resource is denied"},
        ]
    )
    runtime = _fargate_runtime(docker_runtime=docker_runtime)

    with pytest.raises(ContainerRuntimeError) as excinfo:
        runtime.build(context_dir="/tmp/ctx", tag="verity-model:mv_1")

    # Verify the message is the clean form, not double-wrapped
    error_msg = str(excinfo.value)
    assert error_msg.startswith("ECR push failed:")
    assert "failed to push image to ECR: ECR push failed" not in error_msg


def test_fargate_subnets_default_to_empty_list_when_not_provided_and_env_unset(monkeypatch):
    monkeypatch.delenv("VERITY_FARGATE_SUBNETS", raising=False)

    runtime = FargateRuntime(
        region="us-east-1",
        cluster="verity-cluster",
        ecr_repository_uri=ECR_REPO,
        execution_role_arn="arn:aws:iam::504509954111:role/verity-ecs-task-execution-role",
        subnets=None,
        security_group="sg-abc",
        log_group="/ecs/verity-model",
        docker_runtime=FakeDockerRuntimeForFargate(),
        ecs_client=object(),
        ecr_client=FakeEcrClient(),
        ec2_client=object(),
    )

    assert runtime.subnets == []


class FakeEcsClientForRun:
    def __init__(self, task_statuses=None):
        self.registered = []
        self.run_task_calls = []
        self.describe_calls = 0
        # Each describe_tasks call pops the next status; last one repeats.
        self._statuses = list(task_statuses or ["RUNNING"])

    def register_task_definition(self, **kwargs):
        self.registered.append(kwargs)
        return {"taskDefinition": {"taskDefinitionArn": "arn:aws:ecs:task-def:1"}}

    def run_task(self, **kwargs):
        self.run_task_calls.append(kwargs)
        return {"tasks": [{"taskArn": "arn:aws:ecs:task:abc", "lastStatus": "PROVISIONING"}]}

    def describe_tasks(self, *, cluster, tasks):
        self.describe_calls += 1
        status = self._statuses.pop(0) if len(self._statuses) > 1 else self._statuses[0]
        return {
            "tasks": [
                {
                    "taskArn": tasks[0],
                    "lastStatus": status,
                    "attachments": [
                        {
                            "type": "ElasticNetworkInterface",
                            "details": [{"name": "networkInterfaceId", "value": "eni-xyz"}],
                        }
                    ],
                }
            ]
        }


class FakeEc2ClientForRun:
    def describe_network_interfaces(self, *, NetworkInterfaceIds):
        assert NetworkInterfaceIds == ["eni-xyz"]
        return {"NetworkInterfaces": [{"Association": {"PublicIp": "203.0.113.10"}}]}


def _fargate_runtime_for_run(ecs_client=None, ec2_client=None):
    return FargateRuntime(
        region="us-east-1",
        cluster="verity-cluster",
        ecr_repository_uri=ECR_REPO,
        execution_role_arn="arn:aws:iam::504509954111:role/verity-ecs-task-execution-role",
        subnets=["subnet-a", "subnet-b"],
        security_group="sg-abc",
        log_group="/ecs/verity-model",
        docker_runtime=FakeDockerRuntimeForFargate(),
        ecs_client=ecs_client or FakeEcsClientForRun(),
        ecr_client=FakeEcrClient(),
        ec2_client=ec2_client or FakeEc2ClientForRun(),
    )


def test_fargate_run_registers_a_task_definition_naming_the_pushed_image():
    ecs = FakeEcsClientForRun()
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    runtime.run(tag="verity-model:mv_1")

    registered = ecs.registered[0]
    assert registered["family"] == "verity-model"
    assert registered["requiresCompatibilities"] == ["FARGATE"]
    assert registered["cpu"] == "256"
    assert registered["memory"] == "512"
    assert registered["executionRoleArn"] == "arn:aws:iam::504509954111:role/verity-ecs-task-execution-role"
    container_def = registered["containerDefinitions"][0]
    assert container_def["image"] == f"{ECR_REPO}:mv_1"
    assert container_def["portMappings"] == [{"containerPort": 8000, "protocol": "tcp"}]
    assert container_def["logConfiguration"]["options"]["awslogs-group"] == "/ecs/verity-model"


def test_fargate_run_launches_with_a_public_ip_in_the_configured_network():
    ecs = FakeEcsClientForRun()
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    runtime.run(tag="verity-model:mv_1")

    launch = ecs.run_task_calls[0]
    assert launch["cluster"] == "verity-cluster"
    assert launch["launchType"] == "FARGATE"
    network = launch["networkConfiguration"]["awsvpcConfiguration"]
    assert network["subnets"] == ["subnet-a", "subnet-b"]
    assert network["securityGroups"] == ["sg-abc"]
    assert network["assignPublicIp"] == "ENABLED"


def test_fargate_run_polls_until_running_then_resolves_the_public_ip():
    ecs = FakeEcsClientForRun(task_statuses=["PROVISIONING", "PENDING", "RUNNING"])
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    result = runtime.run(tag="verity-model:mv_1")

    assert ecs.describe_calls == 3
    assert result == {
        "container_id": "arn:aws:ecs:task:abc",
        "endpoint_url": "http://203.0.113.10:8000",
        "host_port": None,
    }


def test_fargate_run_gives_up_if_the_task_never_reaches_running():
    ecs = FakeEcsClientForRun(task_statuses=["PROVISIONING"])
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    with pytest.raises(ContainerRuntimeError):
        runtime.run(tag="verity-model:mv_1", poll_timeout=0.2, poll_interval=0.05)


def test_fargate_run_raises_with_the_reason_when_run_task_reports_a_failure():
    ecs = FakeEcsClientForRun()
    ecs.run_task = lambda **kwargs: {
        "tasks": [],
        "failures": [{"reason": "RESOURCE:SUBNET", "arn": None}],
    }
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    with pytest.raises(ContainerRuntimeError, match="RESOURCE:SUBNET"):
        runtime.run(tag="verity-model:mv_1")


def test_fargate_run_raises_immediately_with_the_reason_when_the_task_stops():
    class FailingEcsClient(FakeEcsClientForRun):
        def describe_tasks(self, *, cluster, tasks):
            return {
                "tasks": [
                    {
                        "taskArn": tasks[0],
                        "lastStatus": "STOPPED",
                        "stoppedReason": "CannotPullContainerError: image not found",
                        "containers": [{"reason": "CannotPullContainerError"}],
                        "attachments": [],
                    }
                ]
            }

    runtime = _fargate_runtime_for_run(ecs_client=FailingEcsClient())

    start = time.monotonic()
    with pytest.raises(ContainerRuntimeError, match="CannotPullContainerError"):
        runtime.run(tag="verity-model:mv_1")
    assert time.monotonic() - start < 5


class FakeEcsClientForStop:
    def __init__(self, raise_on_stop=None):
        self.stop_calls = []
        self._raise = raise_on_stop

    def stop_task(self, **kwargs):
        if self._raise:
            raise self._raise
        self.stop_calls.append(kwargs)


def test_fargate_stop_calls_ecs_stop_task_with_the_cluster_and_task_arn():
    ecs = FakeEcsClientForStop()
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    runtime.stop(container_id="arn:aws:ecs:task:abc")

    assert ecs.stop_calls == [{"cluster": "verity-cluster", "task": "arn:aws:ecs:task:abc"}]


def test_fargate_stop_wraps_a_failure_in_container_runtime_error():
    ecs = FakeEcsClientForStop(raise_on_stop=RuntimeError("task already stopped"))
    runtime = _fargate_runtime_for_run(ecs_client=ecs)

    with pytest.raises(ContainerRuntimeError):
        runtime.stop(container_id="arn:aws:ecs:task:abc")


def test_fargate_uses_the_named_aws_profile_when_one_is_configured(monkeypatch):
    # The server's own AWS_* env vars can belong to a different (e.g. S3-only) identity
    # than the one allowed to drive ECS. An explicit profile is how the runtime opts out
    # of those env vars — boto3 skips the env provider when a profile is named.
    sessions = []

    class FakeSession:
        def __init__(self, profile_name=None):
            sessions.append(profile_name)

        def client(self, service, region_name=None):
            return f"{service}-client"

    import boto3

    monkeypatch.setattr(boto3, "Session", FakeSession)
    runtime = FargateRuntime(
        region="us-east-1",
        ecr_repository_uri=ECR_REPO,
        execution_role_arn="arn:aws:iam::504509954111:role/verity-ecs-task-execution-role",
        security_group="sg-abc",
        profile="ops",
    )

    assert runtime.ecs == "ecs-client"
    assert sessions == ["ops"]


def test_fargate_reads_the_profile_from_the_environment(monkeypatch):
    monkeypatch.setenv("VERITY_FARGATE_AWS_PROFILE", "ops")

    runtime = _fargate_runtime_for_run()

    assert runtime.profile == "ops"


def test_fargate_is_running_is_true_only_for_a_running_task():
    runtime = _fargate_runtime_for_run(ecs_client=FakeEcsClientForRun(task_statuses=["RUNNING"]))
    assert runtime.is_running(container_id="arn:aws:ecs:task:abc") is True

    runtime = _fargate_runtime_for_run(ecs_client=FakeEcsClientForRun(task_statuses=["STOPPED"]))
    assert runtime.is_running(container_id="arn:aws:ecs:task:abc") is False


def test_fargate_is_running_is_false_for_a_task_ecs_no_longer_knows():
    class ForgetfulEcs:
        def describe_tasks(self, *, cluster, tasks):
            return {"tasks": [], "failures": [{"arn": tasks[0], "reason": "MISSING"}]}

    runtime = _fargate_runtime_for_run(ecs_client=ForgetfulEcs())

    assert runtime.is_running(container_id="arn:aws:ecs:task:abc") is False


def test_fargate_is_running_raises_when_ecs_cannot_be_asked():
    class UnreachableEcs:
        def describe_tasks(self, *, cluster, tasks):
            raise RuntimeError("AccessDeniedException")

    runtime = _fargate_runtime_for_run(ecs_client=UnreachableEcs())

    # "Could not ask" is not "not running" — the caller must not retire a deployment
    # on the strength of a permissions error.
    with pytest.raises(ContainerRuntimeError):
        runtime.is_running(container_id="arn:aws:ecs:task:abc")


def test_docker_is_running_reports_the_containers_state():
    class FakeContainer:
        def __init__(self, status):
            self.status = status

    class FakeContainers:
        def __init__(self, status):
            self._status = status

        def get(self, container_id):
            return FakeContainer(self._status)

    class FakeDocker:
        def __init__(self, status):
            self.containers = FakeContainers(status)

    assert DockerRuntime(client=FakeDocker("running")).is_running(container_id="c") is True
    assert DockerRuntime(client=FakeDocker("exited")).is_running(container_id="c") is False


def test_docker_is_running_is_false_for_a_container_docker_no_longer_has():
    import docker.errors

    class FakeContainers:
        def get(self, container_id):
            raise docker.errors.NotFound("no such container")

    class FakeDocker:
        containers = FakeContainers()

    assert DockerRuntime(client=FakeDocker()).is_running(container_id="gone") is False


def test_runtime_for_picks_the_runtime_that_created_the_container(monkeypatch):
    monkeypatch.setenv("VERITY_FARGATE_ECR_URI", ECR_REPO)
    monkeypatch.setenv("VERITY_FARGATE_EXECUTION_ROLE_ARN", "arn:aws:iam::1:role/r")
    monkeypatch.setenv("VERITY_FARGATE_SECURITY_GROUP", "sg-abc")
    # Deliberately the opposite of what the containers were made by: ownership comes
    # from the id, not from whichever runtime the env var selects today.
    monkeypatch.setenv("VERITY_CONTAINER_RUNTIME", "docker")

    ecs_task = "arn:aws:ecs:us-east-1:504509954111:task/verity-cluster/abc"
    assert isinstance(runtime_for(ecs_task), FargateRuntime)
    assert isinstance(runtime_for("8f3c2a1b9d"), DockerRuntime)


@pytest.mark.aws
def test_a_real_model_deploys_to_fargate_and_answers_health(tmp_path):
    """The only test that touches real AWS. Skipped unless VERITY_RUN_FARGATE_LIVE_TEST=1.

    Costs real time (a Fargate task takes 30-90s to reach RUNNING) and a small real
    dollar amount (the task runs for the duration of this test, then is stopped).
    """
    from serving.build import image_tag, render_context

    model = LogisticRegression().fit(
        np.array([[0.0, 1.0], [1.0, 0.0], [0.5, 0.5], [0.2, 0.8]]),
        np.array([0, 1, 0, 1]),
    )
    render_context(
        dest=tmp_path,
        payload=cloudpickle.dumps(model),
        io_schema={
            "n_features": 2,
            "feature_names": None,
            "classes": [0, 1],
            "has_predict_proba": True,
        },
        environment={
            "python_version": "3.12",
            "packages": {
                "scikit-learn": _installed("scikit-learn"),
                "numpy": _installed("numpy"),
                "cloudpickle": _installed("cloudpickle"),
            },
        },
    )

    runtime = FargateRuntime()  # reads all config from VERITY_FARGATE_* env vars
    tag = image_tag("mv_fargate_itest")
    runtime.build(context_dir=str(tmp_path), tag=tag)
    started = runtime.run(tag=tag)
    try:
        assert wait_healthy(url=f"{started['endpoint_url']}/health", timeout=120.0)
    finally:
        runtime.stop(container_id=started["container_id"])
