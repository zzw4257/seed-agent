# Live Drill Review

For FRR/BGP live drills, verify:

1. precheck baseline exists
2. mutation scope is bounded
3. announce evidence exists
4. rollback exists
5. post-rollback verification exists
6. practical impact is explained, not only command success

Watch for noisy shell use:

- `ops_exec` should be targeted
- shell checks on clearly non-FRR nodes are waste

Watch for noisy reporting too:

- full topology recap before anomaly ranking is waste
- raw tool JSON in the user-facing answer is waste
- internal English planning should stay hidden
