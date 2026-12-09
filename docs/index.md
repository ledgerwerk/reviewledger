# Verdictledger documentation

Verdictledger records reproducible inputs, provenance, assessments, and append-only
code-review handouts. The reviewer is an agent or human. Verdictledger itself does
not call an LLM, infer findings, or decide severity.

The main workflow is:

```text
baseline -> context -> review -> revision or comparison
```

A baseline records repository review policy. A context pins a target, goal,
baseline, and evidence. A review records the reviewer-authored result. A revision
adds a version to one review thread, while a comparison evaluates independent
reviews against a shared context and, optionally, explicit adjudication data.

```{toctree}
:maxdepth: 2
:caption: User guide

installation
quickstart
concepts
review-workflow
taskledger-integration
comparisons
storage
cli
development
changelog
```
