"""Outside numbers for industry comparison (change request 2026-11-22 Part B; add-on C-00, C-10, C-11).

    registry.py        build/registry-drafts/benchmarks.yaml (registry/benchmarks.yaml once approved): sources, pairings
    adapters/bls.py    the read-only BLS adapter (GET only, api.bls.gov only, key from the secret store)
    store.py           fetch -> ext_fetch (checksum, vintage, raw bytes kept) -> ext_obs; re-check at sign-off (H-11)
    compare.py         like-for-like comparison lines (B3, H-11) on both engines, stored in ext_comparison
    india.py           C-11: an RBI figure a person downloaded and uploaded (one route, this client only)

Outside numbers carry tag E (external, not checked by Tivor; owner to approve the rule text, B-1). They never mix with
client figures, never appear in a headline and always show "as of". Code fetches them; an AI never does (W8).
"""

TAG = "E"
