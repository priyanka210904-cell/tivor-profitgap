"""The thin Tivor authorization server (02 §7.5; 03 §4.2-4.5), local stand-in for WorkOS AuthKit with the same
interface: RFC 8414 metadata, authorization code + PKCE S256, `iss` in the response (RFC 9207), ES256 access tokens
bound to the MCP URL (RFC 8707), rotating refresh tokens (hashes only), DCR (RFC 7591) and CIMD registrations that
land `pending` until an admin approves them.

- keys:    the ES256 signing key from OAUTH_SIGNING_KEY_FILE (no fallback; refuses without it) and its JWKS
- clients: oauth_clients lookups, redirect rules, DCR, CIMD, pre-registered confidential clients, approve/block
- tokens:  authorization codes, access tokens, refresh rotation and revocation

HTTP endpoints live in services/api/routes/oauth.py. The MCP resource server (services/mcp/auth.py) only needs the
public keys; it never sees this package's secrets and never forwards a token.
"""
