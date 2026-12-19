"""Geração de relatórios de assessment em Markdown."""

from kubeoptix_core_ai.report.markdown import (
    REPORT_FILE_ENCODING,
    REPORT_FILE_LANGUAGE,
    MarkdownReportGenerator,
    build_appendix_filename,
    build_package_filename,
    write_assessment_report,
    write_assessment_package,
    write_assessment_pdf,
)
from kubeoptix_core_ai.report.pipeline import AssessmentBundle, AssessmentPipeline

__all__ = [
    "AssessmentBundle",
    "AssessmentPipeline",
    "build_appendix_filename",
    "MarkdownReportGenerator",
    "REPORT_FILE_ENCODING",
    "REPORT_FILE_LANGUAGE",
    "build_package_filename",
    "write_assessment_report",
    "write_assessment_package",
    "write_assessment_pdf",
]
