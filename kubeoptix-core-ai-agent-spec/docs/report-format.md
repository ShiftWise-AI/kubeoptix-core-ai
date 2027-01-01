# Assessment Report Standard

## Objective

Generate a Markdown report for the analyzed namespace in the selected supported
locale: `pt-BR`, `en-US`, `es-ES`, or `it-IT`.

The reference report should be inspected by the agent to reproduce its organization, tone, tables, and depth.

It is a structural and methodological reference, not a source of data for other namespaces.

## Minimum structure

```markdown
# Workload Assessment

## 1. Executive Summary

## 2. Scope of Analysis

## 3. Data Sources

## 4. Namespace Overview

## 5. Identified Workloads

## 6. CPU Analysis

## 7. Memory Analysis

## 8. QoS Analysis

## 9. Replica Analysis

## 10. Probe Analysis

## 11. Scheduling Analysis

## 12. Storage Analysis

## 13. Events

## 14. Operator Update (OLM)

## 15. Workload × Worknode Correlation

## 16. Identified Anomalies

## 17. Findings

## 18. Optimization Opportunities

## 19. Risks

## 20. Recommendations

## 21. Conclusion

## 22. Analysis Limitations
```

The structure may be adapted after inspection of the reference report.

## Navigation and technical details

The executive summary links to the generated major sections and their technical
appendices. Keep findings, inventories, configuration tables and certificate
inventories in their main sections. Place data sources, file paths and field
references in domain-specific appendix subsections. Link each subsection to its
associated main section in both directions. Never include Secret values.

Certificates from the platform ConfigMaps `openshift-service-ca.crt` and
`kube-root-ca.crt` are retained as collected data but excluded from certificate
findings, risk indicators, and the certificate inventory. Other ConfigMaps and
Secrets remain in scope, even when their names are similar.

For Route TLS probes, report the original verification result and failure reason.
Show any additional unverified handshake separately, including its available
protocol, cipher and key exchange. State that it does not authenticate the
server and may reach a different backend. A missing handshake alone is not
evidence of a weak key; assess certificate metadata independently.

The PDF export uses Pandoc's GFM reader. The report tests validate localized
heading identifiers, internal links, and local assets using that reader when
Pandoc is installed. External documentation destinations are checked for
preservation, not network availability.

## Writing rules

- Write in the selected locale.
- Be technical and objective.
- Do not use alarmist language.
- Do not present inferences as facts.
- Clearly distinguish evidence, analysis, and recommendation.
- State missing data explicitly.
- Avoid generic recommendations.
- Prioritize actionable recommendations.

## Finding model

```markdown
### RES-CPU-001 — Elevated CPU request

**Severity:** HIGH

**Confidence:** HIGH

**Workload:** example

**Evidence:**

- CPU request: `2000m`
- CPU limit: `4000m`
- Replicas: `3`
- Source: `file.yaml`

**Analysis:**

The workload requires 6000m of CPU across three replicas.

**Potential impact:**

This configuration may reserve a significant share of available cluster capacity.

**Recommendation:**

Evaluate the CPU request sizing based on real usage metrics.

**Limitation:**

No CPU usage data is available in the analyzed inputs.
```

## Number rules

- CPU values should preserve units like `m` when appropriate.
- Memory values should preserve units such as `Mi` and `Gi`.
- Do not round values in a way that changes the interpretation.
- Derived totals should indicate that they are calculated values.
- Never invent missing values.

## Runtime metrics

If runtime data is not available, do not create:

- CPU usage;
- memory usage;
- throttling;
- OOMKilled;
- restart count;
- latency;
- throughput.

In that case, explicitly state the limitation.

## Source traceability

Relevant findings should point to the data origin whenever possible.

The implementation must preserve source metadata throughout parsing and normalization.

## File name

The report should be saved as:

`<namespace>.md`

Example:

`my-namespace-prd.md`
