"""API REST FastAPI para health checks e operação em OpenShift."""

from __future__ import annotations

import json
import logging
import os
import signal
import shutil
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from starlette.background import BackgroundTask

from kubeoptix_core_ai.api.assessment import (
    AssessmentService,
    NamespaceNotFoundError,
    dedupe_namespaces,
)
from kubeoptix_core_ai.analysis.certificates import (
    CERTIFICATE_RULE_VERSION,
    assess_certificate,
    build_certificate_readiness,
    normalize_algorithm,
)
from kubeoptix_core_ai import __build_revision__, __version__
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.models.certificate import (
    CertificateAssessment,
    CertificateReadiness,
)
from kubeoptix_core_ai.models.evidence import CollectionMetadata
from kubeoptix_core_ai.models.finding import Finding
from kubeoptix_core_ai.report.pipeline import AssessmentPipeline
from kubeoptix_core_ai.report.markdown import (
    build_appendix_filename,
    build_package_filename,
)
from kubeoptix_core_ai.report.package import (
    ArtifactPackageError,
    ChecksumMismatchError,
    ComponentMissingError,
    IncompleteVersionError,
    InvalidManifestError,
)
from kubeoptix_core_ai.api.progress import (
    ExecutionStatus,
    ExecutionStore,
    RunProgress,
)
from kubeoptix_core_ai.errors import AnalyzerError, ConfigurationError
from kubeoptix_core_ai.visualization.pipeline import report_assets_prefix

DEFAULT_PORT = 8000
MARK_DOWN_FILE_ENV = "MARK_DOWN_FILE"
TMP_DIR = Path("/tmp")

_start_monotonic: float = time.monotonic()
_app_initialized: bool = False
_execution_store = ExecutionStore()
_report_executor = ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="kubeoptix-report",
)


APP_VERSION = __version__
APP_BUILD_REVISION = __build_revision__


class JsonLogFormatter(logging.Formatter):
    """Formata registros de log como JSON para stdout."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.INFO)


configure_logging()
logger = logging.getLogger(__name__)


class LivenessResponse(BaseModel):
    status: str
    check: str


class ReadinessCheck(BaseModel):
    name: str
    status: str
    detail: str | None = None


class ReadinessResponse(BaseModel):
    status: str
    check: str
    checks: list[ReadinessCheck]


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    version: str
    build_revision: str | None = None
    uptime_seconds: float = Field(ge=0)
    mark_down_file: str | None = None


class AnalysisRequest(BaseModel):
    """Corpo da requisição para análise de um ou mais namespaces."""

    namespaces: list[str] = Field(
        ...,
        min_length=1,
        description="Lista com um ou mais namespaces a analisar.",
        examples=[["example-ns-prd"], ["example-ns-prd", "other-ns-prd"]],
    )
    enable_ml: bool = Field(
        default=True,
        description=(
            "Ativa ou desativa a camada ML local. "
            "Quando omitido, a camada ML permanece ativada."
        ),
    )

    @field_validator("namespaces")
    @classmethod
    def validate_namespace_entries(cls, namespaces: list[str]) -> list[str]:
        cleaned: list[str] = []
        for namespace in namespaces:
            if not namespace or not namespace.strip():
                raise ValueError("Cada namespace deve ser uma string não vazia.")
            cleaned.append(namespace.strip())
        return cleaned


class NamespaceReportResponse(BaseModel):
    namespace: str
    report_path: str
    workloads_analyzed: int = Field(ge=0)
    finding_count: int = Field(ge=0)
    evidence_status_counts: dict[str, int] = Field(default_factory=dict)
    collection_metadata: list[CollectionMetadata] = Field(default_factory=list)
    version_id: str = ""
    package_id: str = ""
    manifest_path: str | None = None
    compatibility_mode: str = "legacy-files-adapter"


class AnalysisResponse(BaseModel):
    """Resultado da análise com caminhos dos relatórios Markdown gerados."""

    status: str
    reports: list[NamespaceReportResponse]


class CertificateAssessmentResponse(BaseModel):
    """Contrato estruturado do domínio de segurança de certificados."""

    namespace: str
    assessment_version: str = "certificate-intelligence/v1"
    rule_version: str = CERTIFICATE_RULE_VERSION
    assessment_timestamp: datetime
    certificates: list[CertificateAssessment]
    indicators: CertificateReadiness


class CertificateInventoryResponse(BaseModel):
    namespace: str
    assessment_timestamp: datetime
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    certificates: list[CertificateAssessment]


class CertificateDistributionResponse(BaseModel):
    namespace: str
    assessment_timestamp: datetime
    distributions: dict[str, Any]


class CertificateFindingsResponse(BaseModel):
    namespace: str
    assessment_timestamp: datetime
    total: int = Field(ge=0)
    findings: list[Finding]


class ReportAcceptedResponse(BaseModel):
    """Resposta imediata ao iniciar geração assíncrona de relatório."""

    execution_id: str
    status: str
    progress: int = Field(ge=0, le=100)
    current_stage: str = ""
    current_file: str | None = None
    # Aliases matching kubeoptix-analyzer's /analysis/status payload.
    phase: str = ""
    running: bool = False
    files_processed: int = Field(ge=0, default=0)
    files_total: int = Field(ge=0, default=0)


class ReportStatusResponse(BaseModel):
    """Estado de uma execução de análise para polling do frontend."""

    execution_id: str
    status: str
    progress: int = Field(ge=0, le=100)
    message: str = ""
    processed: int = Field(ge=0, default=0)
    total: int = Field(ge=0, default=0)
    report: str | None = None
    error: str | None = None
    current_stage: str = ""
    current_file: str | None = None
    # Aliases matching kubeoptix-analyzer's /analysis/status payload.
    phase: str = ""
    running: bool = False
    files_processed: int = Field(ge=0, default=0)
    files_total: int = Field(ge=0, default=0)


class DeleteReportRequest(BaseModel):
    """Corpo da requisição para apagar um relatório gerado."""

    nome_do_arquivo: str = Field(
        ...,
        description="Nome do arquivo Markdown ou ZIP gerado em /app/data/reports.",
        examples=["example-ns-prd.md", "example-ns-prd.zip"],
    )

    @field_validator("nome_do_arquivo")
    @classmethod
    def validate_markdown_filename(cls, value: str) -> str:
        filename = value.strip()
        path = Path(filename)
        if not filename or path.name != filename or path.suffix.lower() not in {".md", ".zip"}:
            raise ValueError("Informe apenas o nome de um arquivo .md ou .zip.")
        if not path.stem:
            raise ValueError("Informe um nome de arquivo .md ou .zip válido.")
        return filename


class DeleteReportResponse(BaseModel):
    status: str
    report: str
    assets: str
    deleted_assets: bool


def _uptime_seconds() -> float:
    return round(time.monotonic() - _start_monotonic, 3)


def _check_tmp_writable() -> ReadinessCheck:
    probe_file = TMP_DIR / ".write_probe"
    try:
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink(missing_ok=True)
        return ReadinessCheck(name="tmp_writable", status="UP")
    except OSError as exc:
        return ReadinessCheck(
            name="tmp_writable",
            status="DOWN",
            detail=str(exc),
        )


def _check_working_directory() -> ReadinessCheck:
    cwd = Path.cwd()
    if cwd.is_dir():
        return ReadinessCheck(name="working_directory", status="UP", detail=str(cwd))
    return ReadinessCheck(
        name="working_directory",
        status="DOWN",
        detail=f"Diretório inexistente: {cwd}",
    )


def _resolve_mark_down_file() -> Path | None:
    raw = os.getenv(MARK_DOWN_FILE_ENV, "").strip()
    if not raw:
        return None
    return Path(raw)


def _check_mark_down_file() -> ReadinessCheck:
    path = _resolve_mark_down_file()
    if path is None:
        return ReadinessCheck(
            name="mark_down_file",
            status="UP",
            detail="variável não configurada",
        )

    if path.is_file() and os.access(path, os.R_OK):
        return ReadinessCheck(name="mark_down_file", status="UP", detail=str(path))

    parent = path.parent
    if parent.is_dir() and os.access(parent, os.W_OK):
        return ReadinessCheck(
            name="mark_down_file",
            status="UP",
            detail=f"aguardando arquivo em {path}",
        )

    return ReadinessCheck(
        name="mark_down_file",
        status="DOWN",
        detail=f"caminho indisponível: {path}",
    )


def _check_app_initialized() -> ReadinessCheck:
    if _app_initialized:
        return ReadinessCheck(name="app_initialized", status="UP")
    return ReadinessCheck(
        name="app_initialized",
        status="DOWN",
        detail="Aplicação ainda não concluiu a inicialização",
    )


def _run_readiness_checks() -> list[ReadinessCheck]:
    return [
        _check_app_initialized(),
        _check_tmp_writable(),
        _check_working_directory(),
        _check_mark_down_file(),
    ]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global _app_initialized
    logger.info(
        "Iniciando aplicação",
        extra={
            "event": "startup",
            "version": APP_VERSION,
            "port": _resolve_port(),
            "mark_down_file": str(_resolve_mark_down_file() or ""),
        },
    )
    _app_initialized = True
    yield
    _app_initialized = False
    logger.info("Encerrando aplicação", extra={"event": "shutdown"})


def _resolve_port() -> int:
    raw_port = os.getenv("PORT", str(DEFAULT_PORT))
    try:
        return int(raw_port)
    except ValueError:
        logger.warning("PORT inválida (%s); usando %s", raw_port, DEFAULT_PORT)
        return DEFAULT_PORT


app = FastAPI(
    title="KubeOptix Core AI API",
    version=APP_VERSION,
    lifespan=lifespan,
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.exception(
        "Exceção não tratada",
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "status": "ERROR",
            "message": "Erro interno do servidor",
            "path": request.url.path,
        },
    )


@app.get("/health/live", response_model=LivenessResponse)
async def liveness() -> LivenessResponse:
    return LivenessResponse(status="UP", check="liveness")


@app.get("/health/ready", response_model=ReadinessResponse)
async def readiness() -> JSONResponse:
    checks = _run_readiness_checks()
    all_up = all(check.status == "UP" for check in checks)
    body = ReadinessResponse(
        status="UP" if all_up else "DOWN",
        check="readiness",
        checks=checks,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if all_up else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=body.model_dump(),
    )


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="UP",
        timestamp=datetime.now(tz=UTC).isoformat(),
        version=APP_VERSION,
        build_revision=APP_BUILD_REVISION,
        uptime_seconds=_uptime_seconds(),
        mark_down_file=str(_resolve_mark_down_file()) if _resolve_mark_down_file() else None,
    )


def _load_certificate_assessments(namespace: str):
    service = _get_assessment_service()
    try:
        service.validate_namespaces([namespace])
        config = AnalyzerConfig.from_metadata_dir(service.assessment_dir)
        bundle = AssessmentPipeline(config).run(namespace, enable_ml=False)
    except NamespaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": str(exc),
                "missing_namespaces": exc.missing,
            },
        ) from exc
    except ConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": str(exc)},
        ) from exc

    assessments = tuple(
        assess_certificate(certificate, now=bundle.generated_at)
        for certificate in bundle.context.certificates
    )
    return bundle, assessments


@app.get(
    "/api/certificates/{namespace}/summary",
    response_model=CertificateAssessmentResponse,
)
async def certificate_summary(namespace: str) -> CertificateAssessmentResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    return CertificateAssessmentResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        certificates=list(assessments),
        indicators=build_certificate_readiness(assessments, now=bundle.generated_at),
    )


@app.get(
    "/api/certificates/{namespace}/inventory",
    response_model=CertificateInventoryResponse,
)
async def certificate_inventory(
    namespace: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
    search: str | None = None,
    quantum: str | None = None,
    legacy: bool | None = None,
    risk: str | None = None,
    expiration: str | None = None,
) -> CertificateInventoryResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    items = list(assessments)

    if search:
        needle = search.casefold()
        items = [
            item for item in items
            if any(
                needle in (value or "").casefold()
                for value in (
                    item.certificate.subject,
                    item.certificate.common_name,
                    item.certificate.issuer,
                    item.certificate.resource_key,
                    item.certificate.secret_name,
                )
            )
        ]
    if quantum:
        items = [item for item in items if item.quantum_resistance.value == quantum.upper()]
    if legacy is not None:
        items = [item for item in items if item.legacy is legacy]
    if risk:
        items = [item for item in items if item.risk.value == risk.upper()]
    if expiration:
        items = [
            item for item in items
            if item.lifecycle_status.value == expiration.upper()
            or item.lifecycle_band.value == expiration.upper()
        ]

    risk_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNKNOWN": 4}
    lifecycle_order = {
        "EXPIRED": 0,
        "EXPIRING_CRITICAL": 1,
        "EXPIRING_HIGH": 2,
        "EXPIRING_SOON": 3,
        "EXPIRING_MEDIUM": 4,
        "EXPIRING_LOW": 5,
    }
    items.sort(
        key=lambda item: (
            risk_order[item.risk.value],
            lifecycle_order.get(item.lifecycle_band.value, 6),
            0 if item.quantum_resistance.value == "QUANTUM_VULNERABLE" else 1,
            item.certificate.subject or item.certificate.name,
        )
    )

    total = len(items)
    start = (page - 1) * page_size
    return CertificateInventoryResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        total=total,
        page=page,
        page_size=page_size,
        certificates=items[start:start + page_size],
    )


@app.get(
    "/api/certificates/{namespace}/quantum-readiness",
)
async def certificate_quantum_readiness(namespace: str) -> CertificateReadiness:
    bundle, assessments = _load_certificate_assessments(namespace)
    return build_certificate_readiness(assessments, now=bundle.generated_at)


@app.get(
    "/api/certificates/{namespace}/expiration",
    response_model=CertificateDistributionResponse,
)
async def certificate_expiration(namespace: str) -> CertificateDistributionResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    distribution = {
        "EXPIRED": 0,
        "0-7_DAYS": 0,
        "8-30_DAYS": 0,
        "31-60_DAYS": 0,
        "61-90_DAYS": 0,
        "MORE_THAN_90_DAYS": 0,
        "UNKNOWN": 0,
    }
    for item in assessments:
        not_after = item.certificate.not_after
        if not_after is None:
            distribution["UNKNOWN"] += 1
            continue
        if not_after.tzinfo is None:
            not_after = not_after.replace(tzinfo=UTC)
        days = (not_after - bundle.generated_at).total_seconds() / 86400
        if days < 0:
            distribution["EXPIRED"] += 1
        elif days <= 7:
            distribution["0-7_DAYS"] += 1
        elif days <= 30:
            distribution["8-30_DAYS"] += 1
        elif days <= 60:
            distribution["31-60_DAYS"] += 1
        elif days <= 90:
            distribution["61-90_DAYS"] += 1
        else:
            distribution["MORE_THAN_90_DAYS"] += 1
    return CertificateDistributionResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        distributions={"expiration": distribution},
    )


@app.get(
    "/api/certificates/{namespace}/algorithms",
    response_model=CertificateDistributionResponse,
)
async def certificate_algorithms(namespace: str) -> CertificateDistributionResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    public_keys = {
        "RSA": 0, "ECDSA_ECC": 0, "EDDSA": 0, "DSA": 0,
        "ML_DSA": 0, "SLH_DSA": 0, "OTHER_UNKNOWN": 0,
    }
    signatures = {
        "RSA": 0, "ECDSA_ECC": 0, "EDDSA": 0, "DSA": 0,
        "ML_DSA": 0, "SLH_DSA": 0, "OTHER_UNKNOWN": 0,
    }

    def bucket(value: str | None) -> str:
        normalized = normalize_algorithm(value)
        if "MLDSA" in normalized:
            return "ML_DSA"
        if "SLHDSA" in normalized:
            return "SLH_DSA"
        if "RSA" in normalized:
            return "RSA"
        if any(token in normalized for token in ("ECDSA", "ECC", "ECDH", "ECPUBLICKEY")):
            return "ECDSA_ECC"
        if "ED25519" in normalized or "ED448" in normalized or "EDDSA" in normalized:
            return "EDDSA"
        if normalized.startswith("DSA") or "DSA" in normalized:
            return "DSA"
        return "OTHER_UNKNOWN"

    for item in assessments:
        public_keys[bucket(item.certificate.public_key_algorithm)] += 1
        signatures[bucket(item.certificate.signature_algorithm)] += 1
    return CertificateDistributionResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        distributions={"public_key": public_keys, "signature": signatures},
    )


@app.get(
    "/api/certificates/{namespace}/findings",
    response_model=CertificateFindingsResponse,
)
async def certificate_findings(
    namespace: str,
    severity: str | None = None,
    category: str | None = None,
) -> CertificateFindingsResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    del assessments
    findings = [finding for finding in bundle.analysis.findings if finding.category == "CERT"]
    if severity:
        findings = [finding for finding in findings if finding.severity.value == severity.upper()]
    if category:
        findings = [finding for finding in findings if finding.category == category.upper()]
    return CertificateFindingsResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        total=len(findings),
        findings=findings,
    )


@app.get(
    "/api/certificates/{namespace}/namespaces",
    response_model=CertificateDistributionResponse,
)
async def certificate_namespaces(namespace: str) -> CertificateDistributionResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    indicators = build_certificate_readiness(assessments, now=bundle.generated_at)
    return CertificateDistributionResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        distributions={"namespace": indicators.risk_by_namespace},
    )


@app.get(
    "/api/certificates/{namespace}/roadmap",
)
async def certificate_roadmap(namespace: str) -> dict[str, object]:
    bundle, assessments = _load_certificate_assessments(namespace)
    del assessments
    grouped: dict[str, dict[str, object]] = {}
    findings = [finding for finding in bundle.analysis.findings if finding.category == "CERT"]
    for finding in findings:
        priority = finding.remediation_priority or "MEDIUM_TERM"
        group = grouped.setdefault(priority, {
            "priority": priority,
            "finding_count": 0,
            "affected_namespaces": set(),
            "affected_certificates": set(),
            "recommendations": set(),
        })
        group["finding_count"] = int(group["finding_count"]) + 1
        group["affected_namespaces"] = set(group["affected_namespaces"]) | {finding.namespace}
        if finding.certificate_id:
            group["affected_certificates"] = set(group["affected_certificates"]) | {finding.certificate_id}
        if finding.recommendation:
            group["recommendations"] = set(group["recommendations"]) | {finding.recommendation}

    roadmap = []
    for priority in ("IMMEDIATE", "SHORT_TERM", "MEDIUM_TERM", "LONG_TERM"):
        if priority not in grouped:
            continue
        group = grouped[priority]
        roadmap.append({
            "priority": priority,
            "finding_count": group["finding_count"],
            "affected_certificates": len(group["affected_certificates"]),
            "affected_namespaces": sorted(group["affected_namespaces"]),
            "recommendations": sorted(group["recommendations"]),
        })
    return {
        "namespace": namespace,
        "assessment_timestamp": bundle.generated_at,
        "items": roadmap,
    }


@app.get(
    "/api/certificates/{namespace}/{certificate_id}",
)
async def certificate_detail(namespace: str, certificate_id: str) -> CertificateAssessment:
    _, assessments = _load_certificate_assessments(namespace)
    for item in assessments:
        certificate = item.certificate
        candidates = (
            certificate.fingerprint,
            certificate.certificate_id,
            certificate.name,
            certificate.resource_key,
        )
        if certificate_id in candidates:
            return item
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"message": "Certificado não encontrado", "certificate_id": certificate_id},
    )


@app.get(
    "/api/certificates/{namespace}",
    response_model=CertificateAssessmentResponse,
    summary="Consultar segurança e prontidão quântica de certificados",
)
async def certificate_assessment(namespace: str) -> CertificateAssessmentResponse:
    bundle, assessments = _load_certificate_assessments(namespace)
    return CertificateAssessmentResponse(
        namespace=namespace,
        assessment_timestamp=bundle.generated_at,
        certificates=list(assessments),
        indicators=build_certificate_readiness(assessments, now=bundle.generated_at),
    )


def _get_assessment_service() -> AssessmentService:
    return AssessmentService()


def _get_execution_store() -> ExecutionStore:
    return _execution_store


def _get_report_executor() -> ThreadPoolExecutor:
    return _report_executor


def _validate_report_filename(filename: str) -> str:
    cleaned = filename.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Informe apenas o nome de um arquivo .md."},
        )
    path = Path(cleaned)
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned or path.name != cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Nome de arquivo inválido."},
        )
    if not cleaned.lower().endswith((".md", ".zip")):
        cleaned = f"{cleaned}.md"
    return cleaned


def _delete_generated_report(filename: str) -> DeleteReportResponse:
    validated_filename = _validate_report_filename(filename)
    service = _get_assessment_service()
    reports_dir = service.reports_dir
    report_path = (reports_dir / validated_filename).resolve()
    if report_path.parent != reports_dir:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Nome de arquivo inválido."},
        )
    if not report_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Relatório não encontrado.", "report": str(report_path)},
        )

    namespace_stem = report_path.stem
    if namespace_stem.endswith("_appendix"):
        namespace_stem = namespace_stem.removesuffix("_appendix")
    markdown_path = reports_dir / f"{namespace_stem}.md"
    package_path = reports_dir / f"{namespace_stem}.zip"
    appendix_path = reports_dir / build_appendix_filename(namespace_stem)
    if report_path.suffix.lower() == ".zip":
        markdown_path = reports_dir / f"{namespace_stem}.md"
        appendix_path = reports_dir / build_appendix_filename(namespace_stem)
    elif report_path.suffix.lower() == ".md":
        package_path = reports_dir / build_package_filename(namespace_stem)

    assets_path = reports_dir / report_assets_prefix(markdown_path.stem)
    if assets_path.exists() and not assets_path.is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Caminho de assets não é um diretório."},
        )

    report_path.unlink()
    if markdown_path != report_path and markdown_path.is_file():
        markdown_path.unlink()
    if package_path.is_file():
        package_path.unlink()
    if appendix_path.is_file():
        appendix_path.unlink()
    deleted_assets = False
    if assets_path.is_dir():
        shutil.rmtree(assets_path)
        deleted_assets = True

    return DeleteReportResponse(
        status="SUCCESS",
        report=str(report_path),
        assets=str(assets_path),
        deleted_assets=deleted_assets,
    )


def _report_namespace_stem(report_path: Path) -> str:
    return report_path.stem.removesuffix("_appendix")


def _associated_appendices(reports_dir: Path, report_path: Path) -> list[Path]:
    stem = _report_namespace_stem(report_path)
    candidates = {
        reports_dir / build_appendix_filename(stem),
        reports_dir / f"{stem}_appendix.md",
    }
    candidates.update(
        path
        for path in reports_dir.glob(f"{stem}*_appendix*.md")
        if path.is_file()
    )
    for appendix in candidates:
        if appendix.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "INACCESSIBLE_APPENDIX",
                    "message": f"Apêndice inacessível: {appendix.name}",
                },
            )
    return sorted(
        path
        for path in candidates
        if path.is_file() and not path.is_symlink()
    )


def _build_report_package(reports_dir: Path, report_path: Path) -> tuple[str, bytes]:
    if not report_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "REPORT_NOT_FOUND",
                "message": "Relatório não encontrado.",
                "report": report_path.name,
            },
        )
    if report_path.is_symlink():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "INACCESSIBLE_REPORT",
                "message": f"Relatório inacessível: {report_path.name}",
            },
        )

    package = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        with zipfile.ZipFile(package, mode="w", compression=zipfile.ZIP_DEFLATED) as zipped:
            zipped.write(report_path, arcname=report_path.name)
            for appendix in _associated_appendices(reports_dir, report_path):
                zipped.write(appendix, arcname=appendix.name)
        package.seek(0)
        content = package.read()
    finally:
        package.close()

    stem = _report_namespace_stem(report_path)
    return build_package_filename(stem), content


def _run_report_execution(
    execution_id: str,
    namespaces: list[str],
    enable_ml: bool | None,
) -> None:
    store = _get_execution_store()
    progress = RunProgress(store, execution_id, len(namespaces))
    try:
        service = _get_assessment_service()
        service.run(namespaces, enable_ml=enable_ml, progress=progress)
    except Exception as exc:
        logger.exception(
            "Falha na execução assíncrona do relatório",
            extra={"execution_id": execution_id, "namespaces": namespaces},
        )
        progress.failed("Erro durante a análise dos YAMLs", str(exc))


@app.post(
    "/analysis",
    response_model=AnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Executar análise de namespaces",
    response_description="Análise concluída com relatórios Markdown gerados.",
)
def run_analysis(request: AnalysisRequest) -> AnalysisResponse:
    """
    Executa a análise de um ou mais namespaces e gera relatórios Markdown.

    Os dados de workloads e worknodes são lidos de `/app/data/assessment`
    (ou `KUBEOPTIX_METADATA_DIR`). Os relatórios são gravados em
    `/app/data/reports` (ou `KUBEOPTIX_OUTPUT_DIR`).

    **Exemplo de requisição (um namespace):**

    ```json
    {
      "namespaces": ["example-ns-prd"]
    }
    ```

    **Exemplo de requisição (múltiplos namespaces):**

    ```json
    {
      "namespaces": ["example-ns-prd", "other-ns-prd"],
      "enable_ml": false
    }
    ```

    **Exemplo de resposta (201 Created):**

    ```json
    {
      "status": "SUCCESS",
      "reports": [
        {
          "namespace": "example-ns-prd",
          "report_path": "/app/data/reports/example-ns-prd.md",
          "workloads_analyzed": 3,
          "finding_count": 12,
          "evidence_status_counts": {
            "confirmed": 8,
            "probable": 4
          },
          "collection_metadata": [
            {
              "domain": "namespace",
              "state": "unknown",
              "temporal_scope": "snapshot",
              "limitation": "Collection window, freshness and completeness were not provided."
            }
          ]
        }
      ]
    }
    ```
    """
    service = _get_assessment_service()
    store = _get_execution_store()
    execution = store.create(request.namespaces)
    succeeded = False
    try:
        result = service.run(
            request.namespaces,
            enable_ml=request.enable_ml,
        )
        succeeded = True
    except NamespaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": str(exc),
                "missing_namespaces": exc.missing,
            },
        ) from exc
    except ConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": str(exc)},
        ) from exc
    except ArtifactPackageError as exc:
        raise _package_http_error(exc) from exc
    except AnalyzerError as exc:
        logger.exception(
            "Falha na análise de namespaces",
            extra={"namespaces": request.namespaces},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"message": str(exc)},
        ) from exc
    finally:
        store.update(
            execution.execution_id,
            status=ExecutionStatus.COMPLETED if succeeded else ExecutionStatus.ERROR,
        )

    return AnalysisResponse(
        status=result.status,
        reports=[
            NamespaceReportResponse(
                namespace=report.namespace,
                report_path=str(report.report_path),
                workloads_analyzed=report.workloads_analyzed,
                finding_count=report.finding_count,
                evidence_status_counts=report.evidence_status_counts,
                collection_metadata=list(report.collection_metadata),
                version_id=report.version_id,
                package_id=report.package_id,
                manifest_path=(
                    str(report.manifest_path)
                    if report.manifest_path is not None
                    else None
                ),
                compatibility_mode=report.compatibility_mode,
            )
            for report in result.reports
        ],
    )


@app.post(
    "/api/reports",
    response_model=ReportAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Iniciar geração assíncrona de relatórios",
    response_description="Execução aceita; consultar o status pelo execution_id.",
)
@app.post(
    "/reports",
    response_model=ReportAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    include_in_schema=False,
)
async def start_report(request: AnalysisRequest) -> ReportAcceptedResponse:
    """
    Inicia a análise em background e devolve um `execution_id` imediatamente.

    Consulte `GET /api/reports/{execution_id}/status` para acompanhar o
    progresso (0 a 100) até a geração do Markdown.
    """
    ordered = dedupe_namespaces(request.namespaces)
    service = _get_assessment_service()
    try:
        service.validate_namespaces(ordered)
    except NamespaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": str(exc),
                "missing_namespaces": exc.missing,
            },
        ) from exc
    except ConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": str(exc)},
        ) from exc

    store = _get_execution_store()
    snapshot = await run_in_threadpool(store.create, ordered)
    try:
        _get_report_executor().submit(
            _run_report_execution,
            snapshot.execution_id,
            ordered,
            request.enable_ml,
        )
    except Exception:
        store.update(snapshot.execution_id, status=ExecutionStatus.ERROR)
        raise
    return ReportAcceptedResponse(
        execution_id=snapshot.execution_id,
        status=str(snapshot.status),
        progress=snapshot.progress,
        current_stage=snapshot.current_stage,
        current_file=snapshot.current_file,
        phase=snapshot.current_stage,
        running=snapshot.status in {ExecutionStatus.PENDING, ExecutionStatus.RUNNING},
        files_processed=snapshot.processed,
        files_total=snapshot.total,
    )


@app.get(
    "/api/reports/download",
    summary="Baixar todos os relatórios Markdown em ZIP",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Arquivo ZIP contendo os relatórios Markdown.",
            "content": {"application/zip": {}},
        },
        404: {"description": "Nenhum relatório Markdown encontrado."},
        409: {"description": "Há geração de relatório em andamento."},
    },
)
@app.get("/reports/download", include_in_schema=False)
def download_reports(
    version_id: str | None = Query(default=None, alias="versionId"),
) -> StreamingResponse:
    if version_id is not None:
        return _download_version_package(version_id)
    with _get_execution_store().archive_guard() as active:
        if active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "REPORTS_IN_PROGRESS",
                    "message": "Há geração de relatório em andamento.",
                },
            )

        reports_dir = _get_assessment_service().reports_dir
        if not reports_dir.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "NO_REPORTS", "message": "Nenhum relatório Markdown encontrado."},
            )

        reports = sorted(
            path
            for path in reports_dir.iterdir()
            if path.suffix.lower() == ".md"
            and "_appendix" not in path.stem
            and not path.is_symlink()
            and path.is_file()
        )
        if not reports:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "NO_REPORTS", "message": "Nenhum relatório Markdown encontrado."},
            )

        archive = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
        try:
            with zipfile.ZipFile(archive, mode="w", compression=zipfile.ZIP_DEFLATED) as zipped:
                for report in reports:
                    package_name, package_content = _build_report_package(reports_dir, report)
                    zipped.writestr(package_name, package_content)
            archive.seek(0)
        except Exception:
            archive.close()
            raise

        return StreamingResponse(
            archive,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="reports.zip"'},
            background=BackgroundTask(archive.close),
        )


def _download_report_package(filename: str) -> StreamingResponse:
    with _get_execution_store().archive_guard() as active:
        if active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "REPORTS_IN_PROGRESS",
                    "message": "Há geração de relatório em andamento.",
                },
            )

        validated = _validate_report_filename(filename)
        reports_dir = _get_assessment_service().reports_dir
        report_path = reports_dir / validated
        if report_path.suffix.lower() == ".zip":
            report_path = reports_dir / f"{report_path.stem}.md"
        package_name, package_content = _build_report_package(reports_dir, report_path)

        archive = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
        archive.write(package_content)
        archive.seek(0)
        return StreamingResponse(
            archive,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{package_name}"'},
            background=BackgroundTask(archive.close),
        )


def _download_version_package(version_id: str) -> StreamingResponse:
    try:
        package = _get_assessment_service().load_package_version(version_id)
    except ArtifactPackageError as exc:
        raise _package_http_error(exc) from exc
    content = package.zip_bytes()
    report = next(
        component
        for component in package.manifest.components
        if component.component_type == "report"
    )
    package_name = build_package_filename(Path(report.logical_path).stem)
    archive = tempfile.SpooledTemporaryFile(
        max_size=8 * 1024 * 1024,
        mode="w+b",
    )
    archive.write(content)
    archive.seek(0)
    return StreamingResponse(
        archive,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{package_name}"'},
        background=BackgroundTask(archive.close),
    )


def _package_http_error(exc: ArtifactPackageError) -> HTTPException:
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    if isinstance(exc, ComponentMissingError):
        status_code = status.HTTP_404_NOT_FOUND
    elif isinstance(exc, (ChecksumMismatchError, IncompleteVersionError)):
        status_code = status.HTTP_409_CONFLICT
    elif isinstance(exc, InvalidManifestError):
        status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    else:
        status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HTTPException(
        status_code=status_code,
        detail={"code": exc.code, "message": str(exc)},
    )


@app.get(
    "/api/reports/versions/{version_id}/download",
    summary="Baixar um pacote documental persistido por versionId",
)
def download_report_version(version_id: str) -> StreamingResponse:
    return _download_version_package(version_id)


@app.get(
    "/api/reports/{filename}/download",
    summary="Baixar um relatório completo em ZIP",
)
@app.get(
    "/reports/{filename}/download",
    include_in_schema=False,
)
@app.get(
    "/api/reports/download/{filename}",
    include_in_schema=False,
)
def download_report(filename: str) -> StreamingResponse:
    return _download_report_package(filename)


@app.get(
    "/api/reports/{execution_id}/status",
    response_model=ReportStatusResponse,
    summary="Consultar progresso da geração do relatório",
    response_description="Estado atual da execução (polling).",
)
@app.get(
    "/reports/{execution_id}/status",
    response_model=ReportStatusResponse,
    include_in_schema=False,
)
async def report_status(execution_id: str) -> ReportStatusResponse:
    snapshot = _get_execution_store().get(execution_id)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": "Execução não encontrada",
                "execution_id": execution_id,
            },
        )
    return ReportStatusResponse(
        execution_id=snapshot.execution_id,
        status=str(snapshot.status),
        progress=snapshot.progress,
        message=snapshot.message,
        processed=snapshot.processed,
        total=snapshot.total,
        report=snapshot.report,
        error=snapshot.error,
        current_stage=snapshot.current_stage,
        current_file=snapshot.current_file,
        phase=snapshot.current_stage,
        running=snapshot.status in {ExecutionStatus.PENDING, ExecutionStatus.RUNNING},
        files_processed=snapshot.processed,
        files_total=snapshot.total,
    )


@app.delete(
    "/api/reports/{filename}",
    response_model=DeleteReportResponse,
    summary="Apagar relatório Markdown gerado por nome no path",
    response_description="Relatório Markdown e pasta de assets removidos.",
)
@app.delete(
    "/reports/{filename}",
    response_model=DeleteReportResponse,
    include_in_schema=False,
)
async def delete_report_by_path(filename: str) -> DeleteReportResponse:
    """
    Remove um arquivo Markdown gerado e a pasta `<nome>_assets` correspondente pelo nome no path.
    """
    return _delete_generated_report(filename)


@app.delete(
    "/api/reports",
    response_model=DeleteReportResponse,
    summary="Apagar relatório Markdown gerado",
    response_description="Relatório Markdown e pasta de assets removidos.",
)
@app.delete(
    "/reports",
    response_model=DeleteReportResponse,
    include_in_schema=False,
)
async def delete_report(request: DeleteReportRequest) -> DeleteReportResponse:
    """
    Remove um arquivo Markdown gerado e a pasta `<nome>_assets` correspondente.
    """
    return _delete_generated_report(request.nome_do_arquivo)


def main() -> None:
    import uvicorn

    host = os.getenv("KUBEOPTIX_API_HOST", "0.0.0.0")
    port = _resolve_port()
    graceful_timeout = int(os.getenv("GRACEFUL_SHUTDOWN_TIMEOUT", "30"))

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=graceful_timeout,
    )
    server = uvicorn.Server(config)

    def _request_shutdown(signum: int, frame: object | None = None) -> None:
        signal_name = signal.Signals(signum).name
        logger.info(
            "Sinal de encerramento recebido",
            extra={"event": "shutdown_signal", "signal": signal_name},
        )
        server.should_exit = True

    signal.signal(signal.SIGTERM, _request_shutdown)
    signal.signal(signal.SIGINT, _request_shutdown)

    logger.info(
        "Servidor HTTP iniciado",
        extra={"event": "server_start", "host": host, "port": port},
    )
    server.run()


if __name__ == "__main__":
    main()
