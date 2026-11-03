import pytest
from fastapi.testclient import TestClient

from main import app, get_metadata_store, get_predict_transport, get_quality_check, get_telemetry_sink
from serving.sink import TelemetrySink


pytestmark = pytest.mark.usefixtures("as_member")


class FakeStore:
    def __init__(self, version=None, deployment=None):
        self.version = version
        self.deployment = deployment

    def find_model(self, *, workspace_id, name):
        return {"id": "mdl_1"} if self.version or self.deployment else None

    def find_production_version(self, *, model_id):
        return self.version

    def find_live_deployment_for_model(self, *, model_id):
        return self.deployment


class FakeSink:
    def __init__(self, explode=False):
        self.events = []
        self.explode = explode

    def record(self, event):
        if self.explode:
            raise RuntimeError("sink is broken")
        self.events.append(event)


class FakeTransport:
    def __init__(self, payload=None, error=None):
        self.payload = payload or {"predictions": [1], "probabilities": None}
        self.error = error
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json})
        if self.error:
            raise self.error
        payload = self.payload

        class Response:
            @staticmethod
            def json():
                return payload

        return Response()


def _client(store, sink, transport):
    app.dependency_overrides[get_metadata_store] = lambda: store
    app.dependency_overrides[get_telemetry_sink] = lambda: sink
    app.dependency_overrides[get_predict_transport] = lambda: transport
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


LIVE = {
    "id": "dep_1",
    "model_version_id": "mv_1",
    "host_port": 49312,
    "endpoint_url": "http://localhost:49312",
}
VERSION = {"id": "mv_1"}


def test_predict_forwards_the_body_to_the_live_container():
    transport = FakeTransport()
    client = _client(FakeStore(VERSION, LIVE), FakeSink(), transport)

    body = client.post(
        "/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0, 2.0]]}
    ).json()

    assert body["predictions"] == [1]
    assert transport.calls[0]["url"] == "http://localhost:49312/predict"
    assert transport.calls[0]["json"] == {"instances": [[1.0, 2.0]]}


def test_predict_survives_a_non_dict_json_body_from_the_container():
    # The generated serving template always returns a dict today, so `{**prediction,
    # "prediction_id": ...}` is safe in practice — but a non-dict body (e.g. a bare
    # list) would raise TypeError -> an unhandled 500, AFTER telemetry has already been
    # recorded as "ok". The route must degrade gracefully instead.
    transport = FakeTransport(payload=[1, 2, 3])
    client = _client(FakeStore(VERSION, LIVE), FakeSink(), transport)

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 200
    body = response.json()
    assert body["prediction"] == [1, 2, 3]
    assert body["prediction_id"].startswith("pred_")


def test_predict_404s_distinctly_when_the_model_name_is_unknown():
    client = _client(FakeStore(None, None), FakeSink(), FakeTransport())

    response = client.post("/workspaces/u_1/models/nope/predict", json={"instances": [[1.0]]})

    assert response.status_code == 404
    assert "no production version" in response.json()["detail"].lower()


def test_predict_404s_distinctly_when_the_version_is_promoted_but_not_deployed():
    client = _client(FakeStore(VERSION, None), FakeSink(), FakeTransport())

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 404
    # One undifferentiated 404 would conflate "wrong name" with "deploy failed", which
    # are opposite problems with opposite fixes.
    assert "not deployed" in response.json()["detail"].lower()


def test_a_successful_prediction_is_recorded_as_telemetry():
    sink = FakeSink()
    client = _client(FakeStore(VERSION, LIVE), sink, FakeTransport())

    client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0, 2.0]]})

    event = sink.events[0]
    assert event["model_version_id"] == "mv_1"
    assert event["status"] == "ok"
    assert event["latency_ms"] > 0
    # The whole reason api-fication unblocks drift detection: Verity finally sees the
    # inputs. These two columns have existed and stayed null since Falcon shipped.
    assert event["inputs"] == {"instances": [[1.0, 2.0]]}
    assert event["prediction"] == {"predictions": [1], "probabilities": None}


def test_a_failing_prediction_is_recorded_as_an_error_event():
    sink = FakeSink()
    transport = FakeTransport(error=ConnectionError("container is gone"))
    client = _client(FakeStore(VERSION, LIVE), sink, transport)

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 502
    assert sink.events[0]["status"] == "error"
    assert sink.events[0]["error_type"] == "ConnectionError"


def test_a_broken_telemetry_sink_cannot_break_a_working_prediction():
    client = _client(FakeStore(VERSION, LIVE), FakeSink(explode=True), FakeTransport())

    # Falcon's governing rule, applied to the proxy: monitoring must never be why
    # inference fails.
    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 200
    assert response.json()["predictions"] == [1]


# --- the sink itself ---------------------------------------------------------------

class RecordingStore:
    def __init__(self):
        self.batches = []

    def save_telemetry_events(self, *, events):
        self.batches.append(events)
        return len(events)


def test_the_sink_drops_rather_than_blocking_when_its_queue_is_full():
    # flush_interval is parked high so no background thread races the assertion; the
    # sink is never started here, so nothing drains it.
    sink = TelemetrySink(metadata_store=RecordingStore(), maxsize=2, flush_interval=3600)

    for _ in range(5):
        sink.record({"model_version_id": "mv_1"})

    assert sink.dropped == 3


def test_the_sink_writes_queued_events_on_flush():
    store = RecordingStore()
    sink = TelemetrySink(metadata_store=store, maxsize=10, flush_interval=3600)
    sink.record({"model_version_id": "mv_1"})
    sink.record({"model_version_id": "mv_2"})

    assert sink.flush() == 2
    assert len(store.batches[0]) == 2


def test_flushing_an_empty_sink_does_not_call_the_store():
    store = RecordingStore()
    sink = TelemetrySink(metadata_store=store, maxsize=10, flush_interval=3600)

    assert sink.flush() == 0
    assert store.batches == []


def test_a_store_that_raises_on_flush_does_not_propagate():
    class BrokenStore:
        def save_telemetry_events(self, *, events):
            raise RuntimeError("database down")

    sink = TelemetrySink(metadata_store=BrokenStore(), maxsize=10, flush_interval=3600)
    sink.record({"model_version_id": "mv_1"})

    assert sink.flush() == 0  # must not raise


def test_stop_drains_whatever_is_still_queued():
    store = RecordingStore()
    sink = TelemetrySink(metadata_store=store, maxsize=10, flush_interval=3600)
    sink.start()
    sink.record({"model_version_id": "mv_1"})

    sink.stop()

    assert store.batches and store.batches[-1][0]["model_version_id"] == "mv_1"


def test_flush_calls_detect_fn_once_per_distinct_model_version_in_the_batch():
    store = RecordingStore()
    calls = []
    sink = TelemetrySink(
        metadata_store=store, maxsize=10, flush_interval=3600,
        detect_fn=lambda model_version_id: calls.append(model_version_id),
    )
    sink.record({"model_version_id": "mv_1"})
    sink.record({"model_version_id": "mv_1"})
    sink.record({"model_version_id": "mv_2"})

    sink.flush()

    assert sorted(calls) == ["mv_1", "mv_2"]


def test_a_raising_detect_fn_does_not_stop_flush_from_returning_its_count():
    store = RecordingStore()

    def boom(model_version_id):
        raise RuntimeError("detection is broken")

    sink = TelemetrySink(metadata_store=store, maxsize=10, flush_interval=3600, detect_fn=boom)
    sink.record({"model_version_id": "mv_1"})

    assert sink.flush() == 1  # the save succeeded; detection failing must not undo that


def test_flush_with_no_events_never_calls_detect_fn():
    calls = []
    sink = TelemetrySink(
        metadata_store=RecordingStore(), maxsize=10, flush_interval=3600,
        detect_fn=lambda model_version_id: calls.append(model_version_id),
    )

    sink.flush()

    assert calls == []


# --- prediction_id and the outcomes route -------------------------------------------

def test_predict_returns_a_prediction_id():
    client = _client(FakeStore(VERSION, LIVE), FakeSink(), FakeTransport())

    body = client.post(
        "/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0, 2.0]]}
    ).json()

    assert body["prediction_id"].startswith("pred_")


def test_the_prediction_id_is_recorded_on_the_telemetry_event():
    sink = FakeSink()
    client = _client(FakeStore(VERSION, LIVE), sink, FakeTransport())

    body = client.post(
        "/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]}
    ).json()

    assert sink.events[0]["prediction_id"] == body["prediction_id"]


class FakeOutcomeStore:
    def __init__(self, event=None):
        self.event = event
        self.saved_labels = []
        self.checked = []

    def find_telemetry_event_by_prediction_id(self, *, prediction_id):
        return self.event

    def save_label_event(self, *, telemetry_event_id, instance_index, actual):
        self.saved_labels.append(
            {"telemetry_event_id": telemetry_event_id, "instance_index": instance_index, "actual": actual}
        )
        return "lbl_1"


def test_outcomes_404s_for_an_unknown_prediction_id():
    client = _client(FakeOutcomeStore(event=None), FakeSink(), FakeTransport())

    response = client.post(
        "/predictions/pred_nope/outcomes", json={"outcomes": [{"index": 0, "actual": 1}]}
    )

    assert response.status_code == 404


def test_outcomes_422s_for_an_index_outside_the_recorded_predictions():
    event = {"id": 1, "model_version_id": "mv_1", "prediction": {"predictions": [1]}}
    client = _client(FakeOutcomeStore(event=event), FakeSink(), FakeTransport())

    response = client.post(
        "/predictions/pred_abc/outcomes", json={"outcomes": [{"index": 5, "actual": 1}]}
    )

    assert response.status_code == 422


def test_a_valid_outcome_is_saved_and_triggers_the_quality_check():
    event = {"id": 1, "model_version_id": "mv_1", "prediction": {"predictions": [1]}}
    store = FakeOutcomeStore(event=event)
    app.dependency_overrides[get_metadata_store] = lambda: store
    app.dependency_overrides[get_quality_check] = lambda: (
        lambda model_version_id: store.checked.append(model_version_id)
    )
    try:
        response = TestClient(app).post(
            "/predictions/pred_abc/outcomes", json={"outcomes": [{"index": 0, "actual": 1}]}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert store.saved_labels[0]["telemetry_event_id"] == 1
    assert store.checked == ["mv_1"]


# --- a live row whose container has died ----------------------------------------------

from main import get_blob_store, get_container_liveness, get_redeploy  # noqa: E402


class UpdatingStore(FakeStore):
    def __init__(self, version=None, deployment=None):
        super().__init__(version, deployment)
        self.updates = []

    def update_deployment(self, *, deployment_id, **fields):
        self.updates.append({"deployment_id": deployment_id, **fields})


DOCKER_LIVE = {**LIVE, "container_id": "c_dead"}


def _client_with_liveness(store, liveness):
    client = _client(store, FakeSink(), FakeTransport(error=ConnectionError("refused")))
    app.dependency_overrides[get_container_liveness] = lambda: liveness
    return client


def test_a_dead_container_retires_its_live_row_and_says_to_redeploy():
    store = UpdatingStore(VERSION, DOCKER_LIVE)
    client = _client_with_liveness(store, lambda container_id: False)

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    # 503, not 502: nothing is there to answer, and retrying will not change that.
    assert response.status_code == 503
    assert "/model_versions/mv_1/deploy" in response.json()["detail"]
    assert store.updates[0]["deployment_id"] == "dep_1"
    assert store.updates[0]["status"] == "stopped"


def test_a_running_container_that_failed_to_answer_stays_live():
    store = UpdatingStore(VERSION, DOCKER_LIVE)
    client = _client_with_liveness(store, lambda container_id: True)

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 502
    assert store.updates == []


def test_an_unanswerable_liveness_check_never_retires_a_row():
    def cannot_tell(container_id):
        raise RuntimeError("AccessDeniedException")

    store = UpdatingStore(VERSION, DOCKER_LIVE)
    client = _client_with_liveness(store, cannot_tell)

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 502
    assert store.updates == []


# --- POST /model_versions/{id}/deploy ---------------------------------------------------

class RedeployStore:
    def __init__(self, version):
        self.version = version

    def find_model_version(self, *, model_version_id):
        return self.version

    def find_manifest(self, *, model_version_id):
        return {
            "io_schema": {"n_features": 2},
            "environment": {"python_version": "3.12"},
            "framework": "sklearn",
        }


class FakeBlobStore:
    def get(self, sha256):
        assert sha256 == "abc123"
        return b"artifact-bytes"


def _redeploy_client(version, redeploy_fn):
    app.dependency_overrides[get_metadata_store] = lambda: RedeployStore(version)
    app.dependency_overrides[get_blob_store] = lambda: FakeBlobStore()
    app.dependency_overrides[get_redeploy] = lambda: redeploy_fn
    return TestClient(app)


PRODUCTION = {"id": "mv_1", "status": "production", "artifact_sha256": "abc123"}


def test_redeploy_stands_up_the_production_version_from_its_stored_artifact():
    calls = []

    def fake_redeploy(**kwargs):
        calls.append(kwargs)
        return {"id": "dep_2", "status": "live", "endpoint_url": "http://203.0.113.10:8000"}

    response = _redeploy_client(PRODUCTION, fake_redeploy).post("/model_versions/mv_1/deploy")

    assert response.status_code == 200
    assert response.json()["status"] == "live"
    assert calls[0]["model_version_id"] == "mv_1"
    assert calls[0]["payload"] == b"artifact-bytes"
    assert calls[0]["io_schema"] == {"n_features": 2}
    assert calls[0]["framework"] == "sklearn"


def test_redeploy_404s_for_an_unknown_version():
    response = _redeploy_client(None, lambda **kwargs: None).post("/model_versions/mv_x/deploy")

    assert response.status_code == 404


def test_redeploy_refuses_a_version_that_is_not_production():
    # /predict only ever routes to the production version, so serving any other one
    # would stand up a container nothing can reach.
    archived = {**PRODUCTION, "status": "archived"}

    response = _redeploy_client(archived, lambda **kwargs: None).post("/model_versions/mv_1/deploy")

    assert response.status_code == 409


def test_a_failed_redeploy_reports_the_reason():
    from serving.deploy import DeployError

    def failing(**kwargs):
        raise DeployError("Fargate run_task failed: RESOURCE:SUBNET")

    response = _redeploy_client(PRODUCTION, failing).post("/model_versions/mv_1/deploy")

    assert response.status_code == 502
    assert "RESOURCE:SUBNET" in response.json()["detail"]


def test_predict_serves_the_previous_container_after_a_new_promotion():
    # mv_2 was promoted but nobody has deployed it yet. A retrain must not take the endpoint
    # down, so mv_1's container keeps answering, and telemetry goes to the version that served.
    sink = FakeSink()
    transport = FakeTransport()
    store = FakeStore({"id": "mv_2"}, LIVE)
    client = _client(store, sink, transport)

    response = client.post("/workspaces/u_1/models/fraud/predict", json={"instances": [[1.0]]})

    assert response.status_code == 200
    assert transport.calls[0]["url"] == "http://localhost:49312/predict"
    assert sink.events[0]["model_version_id"] == "mv_1"


class ServingStore(RedeployStore):
    """The model is already served by an earlier version."""

    def __init__(self, version, serving):
        super().__init__(version)
        self.serving = serving

    def find_live_deployment_for_model(self, *, model_id):
        return self.serving


def test_deploying_a_new_version_tears_down_the_previous_versions_container():
    calls = []
    app.dependency_overrides[get_metadata_store] = lambda: ServingStore(
        {**PRODUCTION, "model_id": "mdl_1"}, {"id": "dep_1", "model_version_id": "mv_old"}
    )
    app.dependency_overrides[get_blob_store] = lambda: FakeBlobStore()
    app.dependency_overrides[get_redeploy] = lambda: (
        lambda **kwargs: calls.append(kwargs) or {"id": "dep_2", "status": "live"}
    )

    response = TestClient(app).post("/model_versions/mv_1/deploy")

    assert response.status_code == 200
    assert calls[0]["archived_model_version_id"] == "mv_old"


def test_redeploying_the_serving_version_does_not_tear_itself_down():
    # redeploy() already replaces a container for the same version.
    calls = []
    app.dependency_overrides[get_metadata_store] = lambda: ServingStore(
        {**PRODUCTION, "model_id": "mdl_1"}, {"id": "dep_1", "model_version_id": "mv_1"}
    )
    app.dependency_overrides[get_blob_store] = lambda: FakeBlobStore()
    app.dependency_overrides[get_redeploy] = lambda: (
        lambda **kwargs: calls.append(kwargs) or {"id": "dep_2", "status": "live"}
    )

    TestClient(app).post("/model_versions/mv_1/deploy")

    assert calls[0]["archived_model_version_id"] is None


def _access_override(**methods):
    from accounts.access import get_access
    from conftest import AllowAll

    app.dependency_overrides[get_access] = lambda: type("Custom", (AllowAll,), methods)()


def test_deploy_by_a_member_is_forbidden_and_nothing_is_built():
    from fastapi import HTTPException

    def not_owner(self, workspace_id):
        raise HTTPException(403, detail={"code": "owner_only", "message": "Owner only."})

    called = []
    client = _redeploy_client(PRODUCTION, lambda **kwargs: called.append(kwargs))
    _access_override(owned_workspace_by_id=not_owner)

    response = client.post("/model_versions/mv_1/deploy")

    assert response.status_code == 403
    assert called == []


def test_deploy_without_entitlement_returns_402_payment_required():
    called = []
    client = _redeploy_client(PRODUCTION, lambda **kwargs: called.append(kwargs))
    _access_override(
        owned_workspace_by_id=lambda self, workspace_id: {
            "id": workspace_id,
            "role": "owner",
            "deploy_enabled": False,
        }
    )

    response = client.post("/model_versions/mv_1/deploy")

    assert response.status_code == 402
    assert response.json()["detail"]["code"] == "payment_required"
    assert called == []


def test_the_gate_uses_the_one_place_that_decides_entitlement(monkeypatch):
    import main

    client = _redeploy_client(PRODUCTION, lambda **kwargs: {"id": "dep_2", "status": "live"})
    _access_override(
        owned_workspace_by_id=lambda self, workspace_id: {"id": workspace_id, "role": "owner"}
    )
    monkeypatch.setattr(main, "can_deploy", lambda workspace: True)

    assert client.post("/model_versions/mv_1/deploy").status_code == 200


def test_deploying_does_not_reveal_the_containers_own_address():
    # The container has no login of its own. /predict is the door that checks who's calling, so
    # nobody should be handed an address that goes around it.
    response = _redeploy_client(
        PRODUCTION,
        lambda **kwargs: {
            "id": "dep_2",
            "status": "live",
            "endpoint_url": "http://203.0.113.10:8000",
            "host_port": 8000,
            "image_tag": "verity:mv_1",
        },
    ).post("/model_versions/mv_1/deploy")

    assert "203.0.113.10" not in response.text
    assert "host_port" not in response.json()
    assert response.json()["image_tag"] == "verity:mv_1"
