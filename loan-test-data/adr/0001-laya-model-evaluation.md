# ADR 0001. Evaluate Laya model candidates

## Status

Accepted for model evaluation. The Laya MCP server language decision is open.

## Context

The Node MCP server runs classic Laya with `@receptron/laya` 0.2.0. The comparison used ONNX revision `d42786b` and Vega revision `4d20502`. Vega used Python `laya` 0.5.2 and the Qwen3.5 0.8B reader. [Model loader](../laya-model.mjs)

We used 108 synthetic requests to fit the Vega decision head and 36 to calibrate it. We held out 80 requests for evaluation. Each preview used the same workflow and address checks. We measured warm fixture decisions on the same Mac CPU.

| Model | Correct of 48 supported | Wrong fixture | Supported declined | Matches of 32 unsupported | Median warm decision |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pinned classic Laya | 22 | 1 | 25 | 8 | 114 ms |
| Vega before fitting | 15 | 9 | 24 | 8 | 311 ms |
| Vega after fitting | 25 | 0 | 23 | 2 | 304 ms |

The fitted Vega policy sent all three standard fixture requests to review. It also matched one production request and one request to enroll an existing user. The calibration set was too small to establish the target 95% precision band.

## Decision

Keep the pinned classic Laya checkpoint for Node inference. Use the upstream Python tools to fine-tune and calibrate a classic Laya candidate. Export it to the Receptron ONNX format for evaluation. Evaluate fitted Vega policies in a Vega runtime. [Laya fine-tuning](https://github.com/NandhaKishorM/laya#fine-tuning) · [Receptron export](https://github.com/receptron/laya#exporting-the-onnx-bundle-yourself)

## MCP server language criteria

1. Use Python as the primary language for all new MCP servers. Allow an exception only when a required dependency is Node-native and has no viable Python port at comparable maturity.
2. Use TypeScript as the secondary language. Use it only for a server that meets this exception. Name the required Node-native dependency in the server's README and explain why it qualifies. Apply the criteria to each new server.

## Evaluation procedure

1. Record the runtime versions, checkpoint revisions, and Laya questions. Set aside labeled requests before fitting and calibration. Include supported fixtures, unsupported requests, and addresses outside the supported area.
2. In a test checkout, load the exported classic Laya candidate with `modelDir`. Run the same requests in Python and ONNX. Compare the fixture choices and confidence scores. [Model loader](../laya-model.mjs)
3. Run the Lite, Core, and CB+ requests through MCP preview. Compare the candidate and the current model on the held-out requests. Use the same workflow and address checks in each run. [MCP preview tests](../README.md#tests)
4. Record correct fixtures, wrong fixtures, supported requests that return `no_match`, and unsupported requests that match a fixture. Record the warm fixture decision time and the result for each standard request.

## Consequences

The Python training tools produce a candidate for the existing Node server. Each classic Laya candidate needs a compatible ONNX export and a preview evaluation. Revisit the model pin when a candidate passes the standard previews. Use the held-out results and latency to decide whether to adopt it.
