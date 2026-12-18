# RIPE Atlas probe identifier validation

The public probe collector accepts a probe record only when its `id` is a
positive JSON integer. It deliberately does not coerce strings, floating-point
values or booleans into identifiers. In Python, booleans are subclasses of
integers, so an explicit boolean rejection is required.

This prevents malformed upstream payloads from being silently truncated
(for example, converting a fractional ID to an integer) or colliding with a
real probe ID (for example, converting `true` to `1`). Invalid records are
skipped; they are not assigned synthetic identifiers and do not contribute
to public probe counts.

This validation does not infer probe identity, location or ownership. It
continues to include only records explicitly marked public by RIPE Atlas.
