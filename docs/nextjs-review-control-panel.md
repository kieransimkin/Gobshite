# Next.js corpus review control panel

Status: architecture decision and backend preparation; no web frontend or API
server has yet been implemented. Do not extend the Tkinter workstation for
speech review. Preserve the existing text-review tool without adding new Tk
features.

## Design

Use a Next.js App Router application with TypeScript as the operator-facing
control panel. Gobshite's Python daemon remains the collection and qualification
backend; StemLab remains the analysis provider and SonicMoves the synthesis
training owner. Keep the web panel separate from the ordinary Python package
dependency graph. Select a supported Next.js release and lock dependencies at
implementation time.

The browser talks only to authenticated same-origin server routes. A server-side
adapter calls bounded Python operations against a configured private inventory.
The browser must not provide filesystem paths, subprocess arguments, model
credentials, grant database paths or arbitrary URLs. Resolve candidate IDs and
evidence pins on the server. Use explicit authentication, authorization, CSRF
protection for mutations, request size limits and private/no-store audio
responses; do not expose the collection tree as static files. Default local
bind; deployment outside loopback requires deliberate authorization and TLS.

## Review workflow

1. Prioritised, paged candidate queue with region, evidence, duration, quality
   and review-state filters.
2. Native audio player, waveform, zoom and sample-accurate selection; distinguish
   native decoded and local presentation timing from approximate YouTube seek.
3. Original transcript and editable independently reviewed alignment, speaker
   turns, origin context and acoustic evidence. Reuse StemLab outputs; never
   relabel an edited transcript as model-aligned.
4. Explicit dismissal or qualified pending-stage submission, with existing
   grant/qualification checks and a separate final corpus approval workflow.
5. Keyboard navigation, asynchronous progress and durable disposition history.

Use the existing private review queue and disposition journal; server-side
staging resolves operator-configured paths. Never expose this host CLI directly
as a generic remote subprocess or filesystem interface. Provide review audio
through an authorized bounded byte-range endpoint that verifies the committed
asset and current permission. Do not invent speaker consent, accent labels or
training rights.

## Implementation sequence

- Build authenticated, read-only queue, detail and audio endpoints with
  synthetic fixtures and authorization tests.
- Implement the Next.js queue/player/evidence screen and capture screenshot
  evidence of the actual running interface.
- Add independent review editing, staged decision submission and recovery
  status; ensure stale or conflicting prepared evidence fails closed.
- Connect final pending corpus review, collection health, and export status.
  Model training remains solely in SonicMoves.

The initial backend increment records immutable terminal dispositions keyed by
the prepared status digest, uses a durable intent for uncertain staging
transactions, and supports bounded keyset pages. Pages are sorted within each
verified subset, not globally across all candidates. The preparation queue
retains evidence; disposition does not delete source recordings or grant
training access.
