# Observability Surfaces

## Looking glass versus event feed

- Looking glass answers: "What is the current routing state?"
- Event feed answers: "What changed over time?"

Do not treat them as substitutes.

## ExaBGP nodes

- ExaBGP nodes are often tool nodes, not production routers
- Good evidence:
  - peer config
  - event logs
  - dashboard reachability
  - announced route config

## Practical interpretation

When the user asks why path A to B fails:

- route-table view helps explain current path selection
- event feed helps explain recent churn or updates

