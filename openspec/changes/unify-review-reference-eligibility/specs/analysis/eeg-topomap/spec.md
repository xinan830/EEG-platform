## ADDED Requirements

### Requirement: Spatial rule for verified common channel references
PSD and RBP topomaps SHALL resolve a saved physical positive position for a channel reference only if the complete montage proves distinct positives, a single shared negative outside the positives, unit subtraction, and unambiguous output bindings. They SHALL preserve original result order, values and quality. This rule does not apply to arbitrary bipolar or specified-pair outputs.

#### Scenario: Verified shared negative
- **WHEN** the reference is M1 or Cz and the full snapshot satisfies the common reference rule
- **THEN** eligible scalp sites use their saved positive coordinates; excluded or missing sites are not invented

#### Scenario: Unverified group
- **WHEN** only a requested subset shares a negative or a formula is ambiguous
- **THEN** those channel-reference outputs remain spatially ineligible
