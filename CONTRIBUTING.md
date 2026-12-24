# Contributing

Nobody pushes to `main` directly. Every change arrives as a pull request that the owner reviews and merges.

1. Fork the repository and create a branch from `main`.
2. Make one focused change. For anything large, open an issue first.
3. Run the tests for the parts you touched:
   - Desktop agent: `make desktop-install`, then `make desktop-test`
   - Backend: `make backend-test`
   - Browser client: `make web-test`
   - Phone app: `cd mobile && flutter analyze && flutter test`
4. Open a pull request that says what changed and how you tested it.

Never commit keys, passwords or `.env` files. Report security problems privately: see
[SECURITY.md](.github/SECURITY.md).

Contributions are accepted under the project's license, [AGPL-3.0](LICENSE).
