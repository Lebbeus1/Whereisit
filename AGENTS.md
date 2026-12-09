# Repository working rules

- Spell the application name `Whereisit` in user-facing copy.
- Keep documentation, test evidence, screenshots, packages, commit messages,
  author metadata and release notes free of personal workstation details.
  Use placeholders such as `<user>`, `<host>`, `<profile>` and `<workspace>`.
- Do not attribute changes to an assistant, model or provider in repository
  content, commits, pull requests or releases. Use the configured project
  identity for commits, without generated attribution trailers.
- Preserve earlier release artifacts. Give each candidate a new version and
  update the documentation, evidence and manifests before pushing it.
- Run the standalone suites in `tests/README.md`, including the actual mouse
  resize checks and the built-executable smoke when changing window behavior.
