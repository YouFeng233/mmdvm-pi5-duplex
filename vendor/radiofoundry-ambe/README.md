# Fixed AMBE FEC source

Unmodified `core/dmr/ambe/ambeFec.c` and `.h` from RadioFoundry commit
`a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783`, MIT licensed. See LICENSE and
provenance.json for original bytes and SHA-256. Used by the experimental offline
RF privacy primitive; not installed in current firmware. The original AES core
is not vendored: this project uses OpenSSL EVP and compares against the separate
hash-verified reference during tests. Reference test keys are throwaway vectors.

AUTHORS is included unchanged from the same commit. Additional signalling-reference.json pins independent test-only FEC/LC source and Host archive/patch bytes; those extra encoders are not vendored into the runtime.
