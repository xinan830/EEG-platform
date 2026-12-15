# analysis/interactive-research-analysis-lifecycle Specification

## Purpose

Define safe cancellation and result-publication behavior for long-running interactive research-analysis HTTP requests.

## ADDED Requirements

### Requirement: Disconnected request work is cooperatively cancelled

The backend SHALL monitor the lifetime of long-running, request-owned research analyses and signal cooperative cancellation when the client disconnects or the request task is cancelled. The backend SHALL join the worker before releasing request-owned resources and SHALL return a structured cancellation response when a response can still be delivered.

#### Scenario: Client disconnects during analysis

- **WHEN** an entropy, specparam, or microstate HTTP request disconnects while computation is running
- **THEN** the backend signals cancellation and the worker exits at its next declared safe checkpoint
- **AND** the worker does not publish a response-cache entry after cancellation
- **AND** the cancellation response uses HTTP 499 with a stable algorithm-specific error code

#### Scenario: Native calculation is in progress

- **WHEN** cancellation arrives during a single native numerical operation that cannot be interrupted safely
- **THEN** the backend allows that operation to finish, checks cancellation before starting the next operation, and does not claim immediate interruption

### Requirement: Cancellation ownership follows shared-work ownership

The backend SHALL cancel request-owned work only when its owning request is cancelled. A single subscriber cancellation SHALL NOT cancel computation shared with other active waiters.

#### Scenario: One sleep-staging waiter disconnects

- **WHEN** one caller disconnects while waiting for an in-flight sleep-staging computation that has other waiters
- **THEN** only that caller stops waiting
- **AND** the shared sleep-staging computation continues for its remaining waiters

