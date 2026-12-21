# Reporting a security issue

Please keep private code, tokens, local paths, session databases and exploit details out of public issues. Use **Security → Report a vulnerability** on GitHub if available. Otherwise open an issue titled **Private reporting channel requested** with no technical or identifying details. Ask the maintainer to arrange a private channel before sending a report.

Include the Relay version, OS, relevant CLI version, the permissions you approved and a minimal reproduction with synthetic data. The current beta is the focus of fixes.

Relay invokes native tools. A worktree isolates files for development but shares Git metadata. A proposed file list is checked before committing and does not enforce operating-system access control. Use trusted repositories, review CLI permissions and inspect the integration diff before merging.
