# endgate_crypto

L1 cryptography primitives library. Uses `#![total]` and depends on `endgate_formats` and `@rattle//library/std`.

## Purpose

Implements the cryptographic algorithms needed for player authentication, DTLS 1.2, TLS 1.3, NetherNet signaling signatures, and control-plane authentication: AES-128-GCM, SHA-2/MD5, HMAC/HKDF, Hash_DRBG, P-256/P-384 ECDSA, X25519, RSA verification, DER/Base64, JWK, X.509, and UUID.

## Modules

- `aes_gcm.rt`: AES-128-GCM key schedule, block cipher, and authenticated encryption using 128-bit `Simd<u8, 16>` for `x86-64-v3`, with a closed `aes128_gcm_roundtrip` theorem.
- `bigint.rt` / `curve.rt` / `ecdsa.rt` / `x25519.rt`: 256-bit and 384-bit big integer and field arithmetic (`Fe256`, `Fe384`), Jacobian scalar multiplication on NIST P-256 and P-384, ES256/ES384 signing and verification, and X25519 key agreement.
- `sha256.rt` / `sha512.rt` / `md5.rt` / `hmac.rt` / `drbg.rt`: SHA-256/384/512, MD5, HMAC-SHA256/384, HKDF-SHA256, and Hash_DRBG.
- `rsa.rt` / `der.rt` / `base64.rt`: RSA PKCS#1 v1.5 and PSS verification (`BigUint` limit `MAX_RSA_LIMBS`), ASN.1 DER and SPKI codecs, and standard/URL-safe Base64.
- `jwk.rt` / `x509.rt` / `uuid.rt`: Xbox Live Discovery, OpenID, and JWKS parsing, X.509 chain and wildcard hostname verification, and offline/XUID UUID derivation.
- `specs/` / `proofs/`: 16 `.antt` specifications and proofs including `AesGcmProofs.antt`. In `endgate_shell`, ECDSA and RSA calls run on `ComputePool` worker threads.

## Verification

Use 128-bit `Simd<u8, 16>` when writing vectorized code targeting `x86-64-v3`.

```shell
bazel test //crates/endgate_crypto/tests/core:crypto_core_tests_test \
           //crates/endgate_crypto/tests/ecdsa:crypto_ecdsa_tests_test \
           //crates/endgate_crypto/tests/shader:crypto_shader_tests_test \
           //crates/endgate_crypto/tests/tls:crypto_tls_tests_test
```
