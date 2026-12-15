## ADDED Requirements

### Requirement: PAC HTTP success preserves audit correlation
The PAC API SHALL persist a successful analysis through the production audit service with explicit recording identity, request correlation and scientific parameters before returning its typed result.

#### Scenario: A real audit service is present
- **WHEN** a valid PAC request completes with an assigned request id
- **THEN** the endpoint returns HTTP 200 and the persisted pac.analyze event contains that request id, recording id, algorithm version, surrogate count and comparison family size
