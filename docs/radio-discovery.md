# Radio station metadata discovery (no recording)

Set `GOBSHITE_RADIO_DISCOVERY` in the daemon's environment
to an absolute path to a reviewed inventory such as
`examples/radio-discovery.json`. Each selected confirmed-studio source is
looked up in the Radio Browser directory at most once per configured interval
(minimum one hour), with a one-minute inter-request delay and persisted
exponential failure backoff. Use the authenticated
`GET /v1/geezers/intake/radio-discovery/status` endpoint or
`gobshite-doctor --json` to inspect matches, no-matches and failures. The
worker stores only directory metadata, not stream URLs, and never opens
returned audio/player URLs, records broadcasts, transcribes or approves
training data. A directory match is not a programme schedule, speech-only
evidence, local production confirmation or recording permission. Those remain
separate prerequisites for the existing bounded radio capture pipeline.
