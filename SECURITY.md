# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately through GitHub instead: on the repository's **Security** tab, choose **Report a vulnerability**.

Include what you found, how to reproduce it, and the commit of Parity you used. You should get a reply within a week. If the report is confirmed, a fix is released and the advisory is published with credit to you, unless you prefer otherwise.

## Supported versions

Only the latest commit on `main` gets security fixes.

## What counts

Parity gives a language model write access to a dbt project and feeds it legacy SQL that someone else wrote. [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) lists each threat with its control and test. These are in scope:

- A false **VERIFIED**: any way for the agent, legacy code or agent-written files to produce VERIFIED when the outputs differ
- Text in a legacy procedure (comments, string literals, object names) that changes what the agent can do, not just what it says
- The agent reading or writing files outside the output `models/` folder, or reading the reference models in `evals/reference/`
- dbt Jinja, model YAML or model SQL that runs code, reads files, the network or the environment, or escapes DuckDB's external-access setting
- Agent or legacy text that forges the Markdown report, such as a fake status heading or hidden Unicode
- The SQL Server password or a Databricks token reaching the model, a log, a report or a file on disk
- Ported SQL on Databricks reading secrets, files or tables outside the run, or the run creating or dropping objects other than its own `parity_*` scratch schemas
- `parity mcp` or the GitHub Action running a caller's own SQL on SQL Server or reaching files outside their declared roots
- A run spending past `--max-budget-usd`

Problems in SQL Server, DuckDB, dbt, sqlglot, the Claude CLI or other dependencies should go to their maintainers.
