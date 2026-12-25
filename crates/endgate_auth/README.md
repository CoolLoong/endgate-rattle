# endgate_auth

L2 authentication and token verification library. Uses `#![total]` and depends on `endgate_crypto` and `endgate_formats`.

## Purpose

Parses Bedrock login requests, verifies Xbox Live online tokens, decodes offline self-signed tokens, signs server handshake JWTs, and verifies binding between NetherNet signaling offers and login identities.

## Modules

- `jwt.rt` / `jwks.rt`: `JsonWebToken` parsing, ES384 signing, and P-384 SPKI Base64 encoding; `jwks.rt` parses Xbox Live Discovery, OpenID configuration, and JWKS public key snapshots from `DISCOVERY_URI`.
- `request.rt` / `token.rt`: parses length-prefixed auth payloads and `ClientData` JSON from `Login` packets, sanitizes virtual hostnames with `clean_vhost`, and builds `GameProfile`, `GameServerToken`, and server handshake JWTs (`build_server_handshake_jwt`).
- `online.rt` / `verify.rt`: looks up JWKS keys by `kid` in online mode, checks RS256 signatures, time windows (including `NBF_SKEW_S` skew), and audience (`MULTIPLAYER_AUDIENCE`); accepts self-signed tokens in offline mode.
- `binding.rt`: `verify_offer_identity` and `verify_offer_binding` check that the signaling offer identity matches the login client public key and XUID to prevent session hijacking.
- `specs/` / `proofs/`: `Binding.antt`, `Jwt.antt`, `Online.antt`, `Request.antt`, and `Token.antt` specify token decoding and binding predicates.

## Verification

```shell
bazel test //crates/endgate_auth/tests:auth_tests_test
```
