# Security

Found a way to read someone's data or keys? Please report it privately, with **Report a vulnerability** under this repository's Security tab. If that button isn't there, open an issue that only asks for a private way to get in touch. Leave real health data, routes and keys out of it.

This is a hobby project, without a promised response time. Only the latest version gets fixes.

## If you run it

- On your own computer there is no sign-in, so the app only answers on that computer. Keep it that way: don't publish its port.
- Online, keep `AUTH_REQUIRED=true` and the other rules in [docs/DEPLOY.md](docs/DEPLOY.md). It is built for one person per installation.
- If a key may have leaked, revoke it first: Garmin's under Settings in Garmin Connect, Anthropic's at platform.claude.com.
