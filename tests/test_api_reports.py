"""Testes da API assíncrona de relatórios com progresso."""

from __future__ import annotations

import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
from kubeoptix_core_ai.api.assessment import AnalysisRunResult, AssessmentService
from kubeoptix_core_ai.api.progress import ExecutionStatus, ExecutionStore
from kubeoptix_core_ai.errors import AnalyzerError
from kubeoptix_core_ai.report.package import (
    ComponentInput,
    build_document_package,
)

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLE_NAMESPACE = "example-ns-prd"
OTHER_NAMESPACE = "other-ns-prd"
POLL_TIMEOUT_SECONDS = 30


@pytest.fixture
def analysis_tree(tmp_path: Path) -> Path:
    base = tmp_path / "assessment"
    for namespace in (EXAMPLE_NAMESPACE, OTHER_NAMESPACE):
        ns = base / namespace
        app = ns / "apps" / "backend-acesso-app"
        (app / "deployments").mkdir(parents=True)
        shutil.copy(
            FIXTURES / "deployment_backend_acesso_app.yaml",
            app / "deployments" / "backend-acesso-app.yaml",
        )
        pods = ns / "resources" / "pods"
        pods.mkdir(parents=True)
        shutil.copy(FIXTURES / "pod_backend_acesso_app.yaml", pods / "pod.yaml")
        metrics = ns / "resources" / "pods.metrics.k8s.io"
        metrics.mkdir(parents=True)
        shutil.copy(FIXTURES / "pod_metrics_backend_acesso_app.yaml", metrics / "m.yaml")

    nodes = base / "worknodes"
    nodes.mkdir()
    shutil.copy(FIXTURES / "node_osc3dv0117.yaml", nodes / "osc3dv0117.yaml")
    return base


@pytest.fixture
def execution_store(monkeypatch: pytest.MonkeyPatch) -> ExecutionStore:
    store = ExecutionStore()
    monkeypatch.setattr(api, "_get_execution_store", lambda: store)
    return store


@pytest.fixture
def reports_client(
    analysis_tree: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    execution_store: ExecutionStore,
) -> TestClient:
    reports_dir = tmp_path / "reports"
    service = AssessmentService(
        assessment_dir=analysis_tree,
        reports_dir=reports_dir,
    )
    monkeypatch.setattr(api, "_get_assessment_service", lambda: service)
    with TestClient(api.app) as test_client:
        yield test_client


def _wait_terminal(client: TestClient, execution_id: str) -> dict:
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/reports/{execution_id}/status")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in {"completed", "error"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"timeout aguardando execução {execution_id}: {last}")


def test_start_report_returns_immediately_with_pending(
    reports_client: TestClient,
) -> None:
    response = reports_client.post(
        "/api/reports",
        json={"namespaces": [EXAMPLE_NAMESPACE], "enable_ml": False},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["progress"] == 0
    assert body["current_stage"] == ""
    assert body["current_file"] is None
    assert body["execution_id"]
    _wait_terminal(reports_client, body["execution_id"])


def test_analysis_request_enables_ml_by_default() -> None:
    request = api.AnalysisRequest(namespaces=[EXAMPLE_NAMESPACE])

    assert request.enable_ml is True


def test_report_status_polls_until_markdown_exists(
    reports_client: TestClient,
) -> None:
    started = reports_client.post(
        "/api/reports",
        json={"namespaces": [EXAMPLE_NAMESPACE], "enable_ml": True},
    )
    execution_id = started.json()["execution_id"]

    final = _wait_terminal(reports_client, execution_id)

    assert final["execution_id"] == execution_id
    assert final["status"] == "completed"
    assert final["progress"] == 100
    assert final["message"] == "Relatório gerado com sucesso"
    assert final["processed"] >= 1
    assert final["total"] >= final["processed"]
    assert final["report"] is not None
    assert Path(final["report"]).is_file()
    assert final["report"].endswith(f"ml-{EXAMPLE_NAMESPACE}.zip")
    assert final["current_stage"] == "Finalização"
    assert final["current_file"] is not None


@pytest.mark.parametrize("endpoint", ["/api/reports/download", "/reports/download"])
def test_download_reports_as_zip(reports_client: TestClient, endpoint: str) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    reports_dir.mkdir(parents=True)
    (reports_dir / "first.md").write_bytes(b"# first\n")
    (reports_dir / "second.MD").write_bytes("# segundo\n".encode("utf-8"))
    (reports_dir / "other.txt").write_text("not a report", encoding="utf-8")
    (reports_dir / "directory.md").mkdir()
    (reports_dir / "linked.md").symlink_to(reports_dir / "first.md")

    response = reports_client.get(endpoint)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="reports.zip"'
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["ml-first.zip", "ml-second.zip"]
        for package_name in archive.namelist():
            with zipfile.ZipFile(BytesIO(archive.read(package_name))) as package:
                assert all(item.compress_type == zipfile.ZIP_DEFLATED for item in package.infolist())
        assert all(item.compress_type == zipfile.ZIP_DEFLATED for item in archive.infolist())


@pytest.mark.parametrize("endpoint", ["/api/reports/download", "/reports/download"])
def test_download_reports_prefers_namespace_packages(
    reports_client: TestClient,
    endpoint: str,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    reports_dir.mkdir(parents=True)
    (reports_dir / "ml-example-ns-prd.md").write_text("# report\n", encoding="utf-8")
    (reports_dir / "ml-example-ns-prd_appendix.md").write_text(
        "# Apêndices\n",
        encoding="utf-8",
    )
    with zipfile.ZipFile(
        reports_dir / "ml-example-ns-prd.zip",
        mode="w",
    ) as archive:
        archive.writestr("ml-example-ns-prd.md", "# report\n")
        archive.writestr("ml-example-ns-prd_appendix.md", "# Apêndices\n")

    response = reports_client.get(endpoint)

    assert response.status_code == 200
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["ml-example-ns-prd.zip"]
        with zipfile.ZipFile(BytesIO(archive.read("ml-example-ns-prd.zip"))) as package:
            assert package.read("ml-example-ns-prd.md") == b"# report\n"


@pytest.mark.parametrize(
    "endpoint",
    [
        "/api/reports/ml-example-ns-prd.md/download",
        "/reports/ml-example-ns-prd.zip/download",
    ],
)
def test_download_one_report_includes_only_edited_report_and_appendix(
    reports_client: TestClient,
    endpoint: str,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    reports_dir.mkdir(parents=True)
    report = reports_dir / "ml-example-ns-prd.md"
    appendix = reports_dir / "ml-example-ns-prd_appendix.md"
    assets = reports_dir / "ml-example-ns-prd_assets"
    report.write_text("# edited report\n", encoding="utf-8")
    appendix.write_text("# edited appendix\n", encoding="utf-8")
    assets.mkdir()
    (assets / "chart.png").write_bytes(b"png")

    response = reports_client.get(endpoint)

    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        'attachment; filename="ml-example-ns-prd.zip"'
    )
    with zipfile.ZipFile(BytesIO(response.content)) as package:
        assert package.namelist() == [
            "ml-example-ns-prd.md",
            "ml-example-ns-prd_appendix.md",
        ]
        assert package.read("ml-example-ns-prd.md") == b"# edited report\n"
        assert package.read("ml-example-ns-prd_appendix.md") == b"# edited appendix\n"


def test_download_one_report_returns_404_when_report_is_missing(
    reports_client: TestClient,
) -> None:
    response = reports_client.get("/api/reports/missing.md/download")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "REPORT_NOT_FOUND"


@pytest.mark.parametrize("endpoint", ["/api/reports/download", "/reports/download"])
def test_download_reports_includes_standalone_appendix(
    reports_client: TestClient,
    endpoint: str,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    reports_dir.mkdir(parents=True)
    (reports_dir / "ml-example-ns-prd.md").write_text("# report\n", encoding="utf-8")
    (reports_dir / "ml-example-ns-prd_appendix.md").write_text(
        "# Apêndices\n",
        encoding="utf-8",
    )

    response = reports_client.get(endpoint)

    assert response.status_code == 200
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["ml-example-ns-prd.zip"]
        with zipfile.ZipFile(BytesIO(archive.read("ml-example-ns-prd.zip"))) as package:
            assert set(package.namelist()) == {
                "ml-example-ns-prd.md",
                "ml-example-ns-prd_appendix.md",
            }
            assert package.read("ml-example-ns-prd_appendix.md") == "# Apêndices\n".encode("utf-8")


@pytest.mark.parametrize(
    "endpoint",
    [
        "/api/reports/versions/version-1/download",
        "/api/reports/download?versionId=version-1",
    ],
)
def test_download_version_uses_persisted_package_not_current_files(
    reports_client: TestClient,
    endpoint: str,
) -> None:
    service = api._get_assessment_service()
    package = build_document_package(
        [
            ComponentInput("report", "ml-sample.md", b"# original\n"),
            ComponentInput("appendix", "ml-sample_appendix.md", b"# appendix\n"),
            ComponentInput("asset", "ml-sample_assets/chart.png", b"png"),
        ],
        package_id="package-1",
        version_id="version-1",
    )
    service.package_store.persist(package)
    service.reports_dir.mkdir(parents=True, exist_ok=True)
    (service.reports_dir / "ml-sample.md").write_bytes(b"# changed\n")

    response = reports_client.get(endpoint)

    assert response.status_code == 200
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert archive.read("ml-sample.md") == b"# original\n"
        assert archive.read("ml-sample_appendix.md") == b"# appendix\n"
        assert archive.read("ml-sample_assets/chart.png") == b"png"
        assert "manifest.json" in archive.namelist()


def test_download_version_rejects_missing_component(reports_client: TestClient) -> None:
    service = api._get_assessment_service()
    package = build_document_package(
        [ComponentInput("report", "ml-sample.md", b"# report\n")],
        package_id="package-1",
        version_id="version-1",
    )
    target = service.package_store.persist(package)
    (target / "components" / "ml-sample.md").unlink()

    response = reports_client.get("/api/reports/versions/version-1/download")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "COMPONENT_MISSING"


@pytest.mark.parametrize("directory_exists", [False, True])
def test_download_reports_returns_404_when_no_markdown_exists(
    reports_client: TestClient, directory_exists: bool
) -> None:
    if directory_exists:
        reports_dir = api._get_assessment_service().reports_dir
        reports_dir.mkdir(parents=True)
        (reports_dir / "other.txt").write_text("not a report", encoding="utf-8")

    response = reports_client.get("/api/reports/download")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "NO_REPORTS"
    assert response.json()["detail"]["message"] == "Nenhum relatório Markdown encontrado."


@pytest.mark.parametrize("endpoint", ["/api/reports/download", "/reports/download"])
@pytest.mark.parametrize("execution_status", [ExecutionStatus.PENDING, ExecutionStatus.RUNNING])
@pytest.mark.parametrize("report_exists", [False, True])
def test_download_blocked_while_report_in_progress(
    reports_client: TestClient,
    execution_store: ExecutionStore,
    endpoint: str,
    execution_status: ExecutionStatus,
    report_exists: bool,
) -> None:
    if report_exists:
        reports_dir = api._get_assessment_service().reports_dir
        reports_dir.mkdir(parents=True)
        (reports_dir / "report.md").write_text("# report\n", encoding="utf-8")
    execution = execution_store.create([EXAMPLE_NAMESPACE])
    execution_store.update(execution.execution_id, status=execution_status)

    response = reports_client.get(endpoint)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "REPORTS_IN_PROGRESS"
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize("execution_status", [ExecutionStatus.COMPLETED, ExecutionStatus.ERROR])
def test_finished_execution_does_not_block_download(
    reports_client: TestClient,
    execution_store: ExecutionStore,
    execution_status: ExecutionStatus,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    reports_dir.mkdir(parents=True)
    (reports_dir / "report.md").write_text("# report\n", encoding="utf-8")
    execution = execution_store.create([EXAMPLE_NAMESPACE])
    execution_store.update(execution.execution_id, status=execution_status)

    assert reports_client.get("/api/reports/download").status_code == 200


def test_synchronous_analysis_blocks_download(
    reports_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()
    release = threading.Event()

    def run_analysis(self: AssessmentService, namespaces: list[str], *, enable_ml: bool) -> AnalysisRunResult:
        started.set()
        assert release.wait(5)
        return AnalysisRunResult(status="SUCCESS", reports=())

    monkeypatch.setattr(AssessmentService, "run", run_analysis)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            reports_client.post, "/analysis", json={"namespaces": [EXAMPLE_NAMESPACE]}
        )
        try:
            assert started.wait(5)
            response = reports_client.get("/api/reports/download")
            assert response.status_code == 409
            assert response.json()["detail"]["code"] == "REPORTS_IN_PROGRESS"
        finally:
            release.set()
        assert future.result(timeout=5).status_code == 201

    assert reports_client.get("/api/reports/download").status_code == 404


def test_failed_report_submission_does_not_block_download(
    reports_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_executor() -> ThreadPoolExecutor:
        raise RuntimeError("executor indisponível")

    monkeypatch.setattr(api, "_get_report_executor", fail_executor)
    with pytest.raises(RuntimeError, match="executor indisponível"):
        reports_client.post("/api/reports", json={"namespaces": [EXAMPLE_NAMESPACE]})

    assert reports_client.get("/api/reports/download").status_code == 404


def test_delete_report_removes_markdown_and_assets(
    reports_client: TestClient,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    report = reports_dir / f"ml-{EXAMPLE_NAMESPACE}.md"
    appendix = reports_dir / f"ml-{EXAMPLE_NAMESPACE}_appendix.md"
    assets = reports_dir / f"ml-{EXAMPLE_NAMESPACE}_assets"
    assets.mkdir(parents=True)
    report.write_text("# report\n", encoding="utf-8")
    appendix.write_text("# Apêndices\n", encoding="utf-8")
    (assets / "chart.png").write_bytes(b"png")

    response = reports_client.request(
        "DELETE",
        "/api/reports",
        json={"nome_do_arquivo": report.name},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUCCESS"
    assert body["report"] == str(report)
    assert body["assets"] == str(assets)
    assert body["deleted_assets"] is True
    assert not report.exists()
    assert not appendix.exists()
    assert not assets.exists()


@pytest.mark.parametrize(
    "filename",
    [
        f"ml-{EXAMPLE_NAMESPACE}.md",
        f"ml-{EXAMPLE_NAMESPACE}_appendix.md",
        f"ml-{EXAMPLE_NAMESPACE}.zip",
    ],
)
def test_delete_report_removes_package_markdown_appendix_and_assets(
    reports_client: TestClient,
    filename: str,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    report = reports_dir / f"ml-{EXAMPLE_NAMESPACE}.md"
    appendix = reports_dir / f"ml-{EXAMPLE_NAMESPACE}_appendix.md"
    package = reports_dir / f"ml-{EXAMPLE_NAMESPACE}.zip"
    assets = reports_dir / f"ml-{EXAMPLE_NAMESPACE}_assets"
    assets.mkdir(parents=True)
    report.write_text("# report\n", encoding="utf-8")
    appendix.write_text("# Apêndices\n", encoding="utf-8")
    with zipfile.ZipFile(package, mode="w") as archive:
        archive.writestr(report.name, "# report\n")
        archive.writestr(appendix.name, "# Apêndices\n")
    (assets / "chart.png").write_bytes(b"png")

    response = reports_client.request(
        "DELETE",
        "/api/reports",
        json={"nome_do_arquivo": filename},
    )

    assert response.status_code == 200
    assert not report.exists()
    assert not appendix.exists()
    assert not package.exists()
    assert not assets.exists()


def test_delete_report_by_path_param_removes_markdown_and_assets(
    reports_client: TestClient,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    report = reports_dir / f"ml-{EXAMPLE_NAMESPACE}.md"
    assets = reports_dir / f"ml-{EXAMPLE_NAMESPACE}_assets"
    assets.mkdir(parents=True)
    report.write_text("# report\n", encoding="utf-8")
    (assets / "chart.png").write_bytes(b"png")

    response = reports_client.delete(f"/api/reports/{report.name}")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUCCESS"
    assert body["report"] == str(report)
    assert body["assets"] == str(assets)
    assert body["deleted_assets"] is True
    assert not report.exists()
    assert not assets.exists()


def test_delete_report_by_path_param_without_api_prefix(
    reports_client: TestClient,
) -> None:
    reports_dir = api._get_assessment_service().reports_dir
    reports_dir.mkdir(parents=True, exist_ok=True)
    report = reports_dir / f"ml-{EXAMPLE_NAMESPACE}.md"
    report.write_text("# report\n", encoding="utf-8")

    response = reports_client.delete(f"/reports/{report.name}")

    assert response.status_code == 200
    assert not report.exists()


def test_delete_report_returns_404_for_missing_markdown(
    reports_client: TestClient,
) -> None:
    response = reports_client.request(
        "DELETE",
        "/api/reports",
        json={"nome_do_arquivo": "missing.md"},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["message"] == "Relatório não encontrado."


def test_delete_report_rejects_path_traversal(
    reports_client: TestClient,
) -> None:
    response = reports_client.request(
        "DELETE",
        "/api/reports",
        json={"nome_do_arquivo": "../outside.md"},
    )

    assert response.status_code == 422


def test_report_progress_evolves_during_run(
    reports_client: TestClient,
) -> None:
    started = reports_client.post(
        "/api/reports",
        json={"namespaces": [EXAMPLE_NAMESPACE], "enable_ml": False},
    )
    execution_id = started.json()["execution_id"]

    seen_progress: list[int] = []
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    final = None
    while time.monotonic() < deadline:
        body = reports_client.get(f"/api/reports/{execution_id}/status").json()
        seen_progress.append(body["progress"])
        if body["status"] in {"completed", "error"}:
            final = body
            break
        time.sleep(0.05)

    assert final is not None
    assert final["status"] == "completed"
    assert seen_progress[0] >= 0
    assert seen_progress[-1] == 100
    assert all(0 <= value <= 100 for value in seen_progress)
    assert seen_progress == sorted(seen_progress)


def test_multiple_executions_have_distinct_ids(
    reports_client: TestClient,
) -> None:
    first = reports_client.post(
        "/api/reports",
        json={"namespaces": [EXAMPLE_NAMESPACE], "enable_ml": False},
    )
    second = reports_client.post(
        "/api/reports",
        json={"namespaces": [OTHER_NAMESPACE], "enable_ml": False},
    )

    first_id = first.json()["execution_id"]
    second_id = second.json()["execution_id"]
    assert first_id != second_id

    first_final = _wait_terminal(reports_client, first_id)
    second_final = _wait_terminal(reports_client, second_id)
    assert first_final["status"] == "completed"
    assert second_final["status"] == "completed"
    assert first_final["report"] != second_final["report"]


def test_unknown_execution_returns_404(reports_client: TestClient) -> None:
    response = reports_client.get("/api/reports/does-not-exist/status")

    assert response.status_code == 404
    assert response.json()["detail"]["execution_id"] == "does-not-exist"


def test_start_report_rejects_unknown_namespace(reports_client: TestClient) -> None:
    response = reports_client.post(
        "/api/reports",
        json={"namespaces": ["missing-ns-prd"]},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["missing_namespaces"] == ["missing-ns-prd"]


def test_report_execution_error_sets_error_status(
    reports_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_run(
        self: AssessmentService,
        namespaces: list[str],
        enable_ml: bool | None = None,
        progress=None,
    ):
        if progress is not None:
            progress.set_running()
            progress.yaml_read_started()
        raise AnalyzerError("Falha simulada")

    monkeypatch.setattr(AssessmentService, "run", _fail_run)

    started = reports_client.post(
        "/api/reports",
        json={"namespaces": [EXAMPLE_NAMESPACE]},
    )
    execution_id = started.json()["execution_id"]
    final = _wait_terminal(reports_client, execution_id)

    assert final["status"] == "error"
    assert final["progress"] < 100
    assert final["error"]
    assert "análise" in final["message"].lower()
    assert final["current_stage"] == "Coleta de dados"
