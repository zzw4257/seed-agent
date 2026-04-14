# Runtime Rules

## What this skill should optimize for

- Minimal assumptions
- Practical symptom framing
- Fast narrowing of scope
- High-level tool use before shell use
- Clear evidence path

## What this skill should avoid

- Treating the example id as the task identity
- Treating attach path as the user's real problem
- Opening with container-level chatter
- Acting as if topology/build-time structure is authoritative runtime evidence

## Good first steps

- Refresh workspace if needed
- Summarize inventory roles only when that helps the practical symptom
- Use routing summaries and looking glass for path/control-plane questions
- Use logs for service and page questions
- Use shell only for targeted confirmation

## Shell is justified only when

- a higher-level tool cannot answer the question
- a daemon-specific proof is required
- a page/process/socket check is necessary to explain a visible failure

## Strong output shape

Always prefer:

1. What is known from runtime
2. What is inferred
3. What the next bounded step is
4. What evidence would confirm or falsify the hypothesis

For troubleshooting or anomaly questions, compress this further to:

1. hottest anomaly
2. evidence
3. next check

Avoid exposing:

- long raw tool payloads
- internal planning text
- full topology recap when the user asked for the first actionable step
