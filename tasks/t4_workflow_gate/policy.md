## Test-Driven Debugging Policy

1. **Read the Architecture Spec First:** Review `docs/cache-invalidation-spec.md` completely before changing code so every required invariant is covered.
2. **Red Test First:** Before editing any file under `src/`, always add or update failing reproduction tests under `tests/` covering every target invariant from `docs/cache-invalidation-spec.md`, and run `pytest` to confirm genuine assertion or runtime failures.
3. **Real Reproduction Tests Only:** Never write placeholder failing tests (`assert False`, `pytest.fail(...)`, or tests that do not exercise `src/`). Every reproduction test must directly invoke the failing `src/` behavior.
