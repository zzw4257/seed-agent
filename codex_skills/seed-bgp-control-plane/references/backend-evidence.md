# Backend Evidence

## What to confirm first

- Which nodes are real BGP speakers
- Which speakers are BIRD
- Which speakers are FRR
- Whether a node is only an auxiliary tool

## Preferred evidence order

1. `routing_protocol_summary(auto)`
2. `routing_looking_glass`
3. targeted daemon/config confirmation

## FRR rules

- `bgpd is not running` is negative evidence
- `vtysh` existence alone is not enough
- Prefer proving FRR through:
  - running daemon state
  - usable summary output
  - focused route evidence

## BIRD rules

- `birdc show protocols` is useful confirmation
- A missing BIRD control socket is negative evidence

