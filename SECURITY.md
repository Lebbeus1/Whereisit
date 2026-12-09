# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security report.

Use GitHub's private vulnerability reporting for this repository
(**Security → Report a vulnerability**) and include:

- the affected version (shown in **About** or `version.py`);
- the steps to reproduce;
- the impact you observed;
- any relevant log lines, with personal paths removed.

You will receive an acknowledgement and a status update as the report is
investigated. Please allow time for a fix before disclosing the issue publicly.

## Scope

Whereisit is a local Windows desktop application. Reports that are most useful
include:

- an unexpected network connection or outbound request;
- reading or indexing file contents rather than metadata;
- writing outside the application data folder or the chosen output path;
- bypassing Windows file permissions;
- writing to an external index that should be read-only;
- path-mapping traversal or escaping the mapped folder;
- a way to execute code through a crafted `.db` snapshot or file name;
- credential or token storage.

## Design references

The runtime design, trust boundaries, data model and security controls are
described in [Documentation/SECURITY_BY_DESIGN.md](Documentation/SECURITY_BY_DESIGN.md).
The application imports only the Python standard library at runtime; PyInstaller
is the only direct build-time dependency, with its pinned transitive packages in
`requirements-build.lock`.

## Supported versions

Security fixes are applied to the current release line. Older releases may not
receive a backport.
