# PV-PP Framework

**Productive Value–Productive Power (PV-PP) | Framework Version 2.3 | Governor Beta 0.9.0b2 (Build 2.3.271)**

The **open-source Productive Value–Productive Power (PV-PP) framework** is a non-scalar approach to modeling human interaction, decision making, behavior, cooperation and viability. This repository provides the public conceptual material, formal framework specifications, technical documentation and executable software implementation.

[Framework website](https://amundsenlance.github.io/pvpp-framework/) · [Technical documentation](Version%202.3/Documentation/) · [Formal framework](Version%202.3/Framework/) · [Runtime source](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/) · [Download runtime ZIP](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source.zip) · [Licensing](#8-licensing-provenance-and-contributions)

> **Software status:** The Governor is an advisory-only beta, intended for research, evaluation and integration experiments. It is not an enforcement or safety system and is not qualified for production use.

## 1. The concept

The framework distinguishes between three related concepts:

- **Productive Value (PV)** — what is transferred, created, preserved, lost or realized through interaction.
- **Productive Power (PP)** — the structured capacity to generate, receive, preserve, protect, apply or recover that value.
- **Perceived Productive Power (PPP)** — the interpreted or projected estimate of capability, which may diverge from actual capability.

PV-PP investigates how interactions change capabilities, how those changes affect future opportunities, and how decisions are shaped by objectives, constraints, information and viability.

Rather than requiring every relevant capability to be reduced to a single utility or reward score, the framework represents capability structure, dependencies and viability conditions explicitly. Its decision architecture addresses the selection of policies under those conditions. Scalar methods may remain useful in appropriate contexts; the framework does not assume that every decision problem requires a non-scalar treatment.

### Introduction and background

- [Public framework overview](https://amundsenlance.github.io/pvpp-framework/) — introduction to the concepts and their applications.
- [Worked example](https://amundsenlance.github.io/pvpp-framework/worked-example.html) — a concrete illustration of the framework.
- [The beginning](https://amundsenlance.github.io/pvpp-framework/the-beginning.html) — historical origin of the model and its early development.
- [Selfish Cooperation](https://amundsenlance.github.io/Selfish-Cooperation/) — book-length introduction to the conceptual foundations and implications of PV-PP.

## 2. The mathematics and formal framework

Framework Version 2.3 provides the formal definitions, architecture, operator specifications, supporting rules and application structures underlying the software implementation.

Begin with the [Mathematics Guide](Version%202.3/Documentation/PVPP_Mathematics_Guide_Master_Ed2.3.pdf) for an organized presentation of the mathematical framework. The detailed specifications are available in the [Framework directory](Version%202.3/Framework/).

| Framework area | Contents |
| --- | --- |
| [10 Core Framework](Version%202.3/Framework/10%20Core%20Framework/) | Canonical formal system, core decision architecture, state representation and supporting specifications. |
| [15 Operators](Version%202.3/Framework/15%20Operators/) | Formal decision operators, constraints, policy construction, selection, realization and supporting protocols. |
| [20 Stack and Layer Governance](Version%202.3/Framework/20%20Stack%20and%20Layer%20Governance/) | Master architecture, stack organization, operator invariants and memory architecture. |
| [30 Applications and Extensions](Version%202.3/Framework/30%20Applications%20and%20Extensions/) | Structured applications, cross-domain mappings, scaling extensions and exploratory research. |

The [Canonical Master Architecture](Version%202.3/Framework/20%20Stack%20and%20Layer%20Governance/Canonical%20Stack%20Maps/PV-PP_Decision_Framework_Canonical_Operator_System_Specification_Master_Architecture_Document_v1.6_Version_2.3.docx) provides a useful entry point to the detailed specifications.

The framework includes canonical, supporting, provisional and exploratory material. Document-level status and revision designations matter: the presence of a document does not by itself establish that its contents are implemented, qualified or supersede another specification.

## 3. Technical documentation

The [Documentation directory](Version%202.3/Documentation/) contains the principal reading and programming materials.

| Document | Purpose |
| --- | --- |
| [Getting Started Guide — Edition 2.3](Version%202.3/Documentation/PVPP_Getting_Started_Ed2.3_draft_C1.pdf) | Introduction and orientation for new readers and developers. |
| [Mathematics Guide — Edition 2.3](Version%202.3/Documentation/PVPP_Mathematics_Guide_Master_Ed2.3.pdf) | Mathematical concepts and formal structure. |
| [Programmer's Guide — Edition 2.3](Version%202.3/Documentation/PVPP_Programmers_Guide_Ed2.3_draft_C4.pdf) | Programming concepts and implementation guidance. |
| [Programmer's Reference — Edition 2.3](Version%202.3/Documentation/PVPP_Programmers_Reference_Ed2.3_draft_C6.pdf) | Detailed programming reference. |
| [Selfish Cooperation](https://amundsenlance.github.io/Selfish-Cooperation/) | Conceptual foundations, human interaction and cooperation. |

The edition 2.3 guides marked as drafts in their filenames are working technical documents. For installation, supported configurations and the exact interface of the distributed beta, consult the runtime-specific documentation and schemas in Section 4.

## 4. Executable software: PV-PP Runtime and Governor

The runtime implements the decision architecture in software. The Governor applies that runtime to the evaluation of AI-agent tool calls, assessing proposed interactions against a modeled unit's state and attaching decision advice to tool results.

The current public source distribution is **Governor Beta 0.9.0b2, Build 2.3.271**, using **Gate API schema v0.4.2**.

| Release property | Status |
| --- | --- |
| Framework | 2.3 |
| Runtime build | 2.3.271 |
| Governor package | `pvpp-governor` 0.9.0b2 |
| Operating mode | Advisory only |
| Production qualification | NO-GO |
| Documented environment | Linux, CPython 3.12 or 3.13; consult the runtime qualification record for tested configurations |
| Runtime software license | Apache-2.0, within the scope of the runtime distribution |

### Download, install and evaluate

- [Download the public runtime source ZIP](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source.zip).
- [Browse the public runtime source](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/).
- [Runtime README — installation and testing](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/README.md).
- [Operator Quickstart](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/release/docs/OPERATOR_QUICKSTART.md).
- [Integration Guide](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/release/docs/INTEGRATION_GUIDE.md).
- [Runtime API reference](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/source/docs/API_REFERENCE.md).

Developers should begin with the runtime README and use its documented dependency installation, wheel build and test procedures. The runtime distribution includes dependency pins, a software bill of materials, public test code and a file checksum manifest.

### Implementation components

| Component | Role |
| --- | --- |
| `source/` | PV-PP decision engine, runtime API and tests. |
| `gate_source/` | Governor Gate and decision/permit protocol. |
| `service_source/` | Service hosting the Gate. |
| `pack_source/` | Reference domain pack and projection integration. |
| `authority_source/` | Reference authority implementation. |
| `connector_source/` | MCP connector for advisory assessment of tool calls. |
| `beta_kit_source/` | Demonstration environment. |
| `release/` | Release documentation, dependency information and distribution tools. |

The reference components and demonstration data are evaluation fixtures, not production-ready authority or domain services.

## 5. Qualification, evidence and limitations

The framework and software are active research and development work. Public availability is intended to enable examination, reproducibility, criticism and independent evaluation; it is not a claim of established scientific consensus or production readiness.

The Governor's recorded development-suite result is **1,397 passed and one failed**, with the historical control failure accepted by the owner as a qualification exception for this build. An additional intermittent observation remains unresolved in the recorded qualification history. The author-run qualification is non-independent. Owner-run verification also recorded a successful Linux aarch64 Docker session on an Apple-silicon Mac; this does not establish native macOS qualification.

The public source distribution is a subset of the development tree. Its available tests, dependencies, packaging differences and any exclusions are documented separately. Refer to the current runtime-specific records for the exact public-suite results rather than assuming that the development-suite counts apply to the public export.

| Evidence and policy | Document |
| --- | --- |
| Qualification and test results | [Qualification Status](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/release/docs/QUALIFICATION_STATUS.md) |
| Release scope and changes | [Beta Release Notes](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/release/docs/RELEASE_NOTES_BETA.md) |
| Known defects and limitations | [Beta Limits](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/release/docs/BETA_LIMITS.md) |
| Public source integrity | [Public file checksum manifest](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/PUBLIC_FILES.sha256) |
| Private security reporting | [Security Policy](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/SECURITY.md) |

The Governor does not prevent an agent from executing an action. Its connector can fail open, and reference components have documented limitations. Independent code review, security assessment and broader external validation remain important areas of future work.

## 6. Research and application areas

The common conceptual and mathematical structure is being investigated across multiple domains, including:

- Human interaction, exchange and cooperation.
- Economics, capability formation and institutional behavior.
- Information quality, perception and decision making.
- Viability, recovery and addiction-related analysis.
- Multi-agent decision systems and AI-agent governance.

These are research application areas, not assertions that the framework has been empirically validated in every domain or that it outperforms established approaches.

Related public work:

- [Selfish Cooperation — book repository](https://github.com/AmundsenLance/Selfish-Cooperation).
- [Asterion PV-PP Benchmark White Paper](https://github.com/AmundsenLance/Asterion-PV-PP-Benchmark-White-Paper).

## 7. Repository layout

```text
pvpp-framework/
├── README.md
├── index.html
├── worked-example.html
├── the-beginning.html
└── Version 2.3/
    ├── Documentation/
    ├── Framework/
    │   ├── license.md
    │   ├── 10 Core Framework/
    │   ├── 15 Operators/
    │   ├── 20 Stack and Layer Governance/
    │   └── 30 Applications and Extensions/
    └── Runtime Version 2.3.271/
        ├── PV-PP-Governor-2.3.271-Public-Source.zip
        └── PV-PP-Governor-2.3.271-Public-Source/
```

## 8. Licensing, provenance and contributions

- **Formal framework documents.** The Version 2.3 Word specifications are licensed under [CC BY 4.0](Version%202.3/Framework/license.md).
- **Technical guides.** The four Edition 2.3 guides license their text under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The documentation ZIP identifies the included book text as CC BY 4.0 and the accompanying code, AI rules and prompts as Apache-2.0.
- **Runtime.** PV-PP Governor Build 2.3.271 is open-source software under [Apache-2.0](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/LICENSE). See the runtime distribution’s NOTICE and licensing metadata for details.

The separately published books, papers and website materials are subject to their own reuse terms.

**Framework author and project owner:** Lance Amundsen, independent researcher and developer.

AI tools have been used in the development and preparation of project materials. The Governor distribution documents Claude (Anthropic) as its developer of record under the direction of Lance Amundsen and identifies its author-run, non-independent qualification status. See the runtime README and qualification documentation for the specific provenance and scope of those claims.

Technical feedback, reproducibility reports and independent evaluation are welcome. For runtime contributions, consult the [Contribution Guidelines](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/CONTRIBUTING.md). Report suspected security vulnerabilities privately using the [Security Policy](Version%202.3/Runtime%20Version%202.3.271/PV-PP-Governor-2.3.271-Public-Source/SECURITY.md), not a public GitHub issue.
