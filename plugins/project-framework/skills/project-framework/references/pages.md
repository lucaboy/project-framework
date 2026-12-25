# Page templates

For area, component and Confluence pages. Write for a reader who does not know the project. Treat word counts as guides. Omit fields without content.

## Human hub context (target: up to 150 words)

```text
Product: what it is, in two sentences.
Audience: users and primary need.
Status: current phase and next milestone.
Key decisions: concise linked decisions.
```

A person writes or confirms this text. An agent can propose a first draft and leaves it alone during routine updates. Repository, tracker and document links belong in the generated **Project map** child from `python3 scripts/project.py hub`. Translate that draft's prose to the confirmed language and preserve its machine-readable JSON.

## Area page (target: up to 400 words, plus diagrams/tables)

```text
Title: area name
Purpose: one or two sentences.
Current state: observed components in a list/table; diagram if the flow needs it.
Planned work: agreed but incomplete work, with actual issue links where available.
Open questions: what needs confirmation.
Sources: repository paths, or “this page” if authoritative; updated <date>.
```

List components as `Component | Purpose | Page`. Link a separate page only when the explanation needs one. Do not create a page solely to fill a template.

## Component page (target: up to 900 words, plus diagrams/tables)

For an independently meaningful component, such as a library, service, application or deployment unit. Use a stable, unique title. Sections should make sense when reached directly through search.

```text
Summary: purpose, users and current status, in at most three sentences.
Facts: type, repository, entry point, dependencies, verification entry point; provenance if derived from another component.
Behavior and boundaries: responsibilities and boundaries with other components.
How it works: the flow that requires reading several files, in numbered steps and a diagram when useful.
Integration points: Type | Name | Location (hooks, endpoints, jobs, tables, external services).
Configuration: option/secret names and storage locations; never secret values.
Release and verification: how to test and release, with a pipeline link.
Decisions and pitfalls: rationale, surprising behavior and known debt.
Sources: key paths; <repository> @ <short commit>; checked <date>.
```

Explain behavior and rationale that would otherwise take several code reads. Link to contracts, signatures and dependency lists in the source. Explain why they matter. Ground claims in inspected files. Label inferences and open questions. Cite evidence for historical decisions. Omit empty sections. A very small component may be better represented by a row in the area table.

## Documentation quality gate

For each in-scope area/component, verify these points against inspected sources. Distinguish missing evidence from topics that do not apply.

- **Purpose and boundary** — explain the responsibility, intended reader and relationship to surrounding components.
- **Behavior** — describe the meaningful flow from entry point through processing/state to output, including relevant failure paths. An inventory of names is insufficient.
- **Interfaces and dependencies** — explain exchanged data, callers, external services and contracts, with source links.
- **Operation** — identify configuration locations, prerequisites, actual verification/release entry points and expected outcomes, or state what could not be tested. Never expose secret values.
- **Decisions and uncertainty** — distinguish observed behavior, requirements, rationale supported by evidence and unresolved questions.
- **Traceability and usability** — reference inspected paths and revisions. Check links, rendered diagrams and that the reader can perform or understand the stated task without missing steps.

An area overview links to component detail instead of repeating it. A small component may share a page only if the required explanation is still present. Judge coverage by the questions answered.

Give procedures prerequisites, steps and results. Document contracts and options in references. Explain behavior and rationale together. Separate these when mixing them obscures the reader's task. Do not add four empty document categories merely to follow a documentation model.

## Diagrams

Each diagram answers one question, such as request flow or release path. Keep labels consistent with prose and use a compact layout (roughly ten nodes is a useful starting point, not a hard limit). Include a nearby text explanation so the information is accessible without the image.

- **Source** — Keep Mermaid (`.mmd`) or uncompressed draw.io (`.drawio`) under `docs/diagrams/`. Prefer draw.io when people need visual editing. Reconcile human edits back to the source before regeneration.
- **draw.io generation** — Use JGraph's `drawio` skill if available or consult its [XML reference](https://github.com/jgraph/drawio-mcp/blob/main/shared/xml-reference.md). Use unique cell IDs, valid geometry, escaped XML, aligned nodes and correct relative coordinates for child elements. Follow the actual format/reference instead of assuming a fixed grid or banning valid XML features.
- **Confluence rendering** — Verify that the space renders the diagram. For draw.io follow the [publication steps](drawio.md). If available, upload the diagram and use the app's valid extension/macro from that site. Check attachment and extension revisions when updating. A successful upload can still display an older version.
- **Fallback** — Export an image from the versioned source and include a source link plus text explanation. Ask before installing a new app or sending diagram contents to another service.
- **Read-back** — Open the published page and inspect the rendered diagram. Connector success alone does not demonstrate rendering. If visual inspection is unavailable, report that limitation rather than declaring the page fully verified.

## Short technical projection

```text
Title: what this page describes
Source: <repository>/<path> @ <short commit>; updated <date>
Purpose: one or two sentences.
<rendered diagram or concise table>
Details: source link.
```

For APIs use `Method | Path | Purpose | Authentication` and link the contract. For flows explain each diagram. For infrastructure show environments and services alongside `Component | Runtime location | Owner`.
